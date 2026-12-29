name: Taipei Parking Crawler v3

on:
  schedule:
    - cron: '0 */6 * * *'   # UTC 00/06/12/18 時 = 台北 08/14/20/02 時
  workflow_dispatch:

permissions:
  contents: write

concurrency:
  group: parking-crawler
  cancel-in-progress: false

jobs:
  crawl:
    runs-on: ubuntu-latest
    timeout-minutes: 360
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0

      - uses: actions/setup-python@v5
        with:
          python-version: '3.12'

      - run: pip install requests

      - name: 擷取（每 60 秒一次，持續 350 分鐘）
        env:
          TDX_CLIENT_ID: ${{ secrets.TDX_CLIENT_ID }}
          TDX_CLIENT_SECRET: ${{ secrets.TDX_CLIENT_SECRET }}
        run: python crawler_v3.py --loop --interval 60 --minutes 350 --out data

      - name: 合併、去重、壓縮並推回儲存庫
        if: always()
        run: |
          git config user.name "github-actions[bot]"
          git config user.email "github-actions[bot]@https://github.com"
          
          # 1. 先把這 350 分鐘抓到的新檔案備份到暫存資料夾
          mkdir -p /tmp/backup_data
          cp -r data/*.csv /tmp/backup_data/ 2>/dev/null || true
          
          # 2. 還原工作區並強制拉取 GitHub 上最新的檔案狀態
          git checkout -- .
          git clean -fd
          git pull origin main
          
          # 3. 合併新舊資料、自動去除重複列並壓縮成 .csv.gz
          python3 -c '
          import glob, os, gzip, csv

          def read_csv_records(filepath):
              opener = gzip.open if filepath.endswith(".gz") else open
              with opener(filepath, "rt", encoding="utf-8-sig") as f:
                  reader = csv.reader(f)
                  header = next(reader, None)
                  rows = list(reader)
              return header, rows

          def deduplicate_and_save(gz_path, file_list):
              header = None
              unique_rows = {}
              for fp in file_list:
                  if not os.path.exists(fp):
                      continue
                  h, rows = read_csv_records(fp)
                  if h and not header:
                      header = h
                  for r in rows:
                      if len(r) >= 2:
                          # 以 (poll_time, car_park_id) 作為唯一鍵值，徹底消除重複膨脹
                          key = (r[0], r[1])
                          unique_rows[key] = r
              if not header:
                  return
              # 依時間與場站代碼排序後寫入壓縮檔
              sorted_rows = [unique_rows[k] for k in sorted(unique_rows.keys())]
              with gzip.open(gz_path, "wt", newline="", encoding="utf-8-sig") as f_out:
                  writer = csv.writer(f_out)
                  writer.writerow(header)
                  writer.writerows(sorted_rows)

          os.makedirs("data", exist_ok=True)

          # 找出所有出現過的日期（包含倉庫既有檔案與本次新抓檔案）
          all_files = glob.glob("data/*.csv*") + glob.glob("/tmp/backup_data/*.csv*")
          dates = set()
          for fp in all_files:
              base = os.path.basename(fp)
              date_part = base.split(".")[0].split("_part")[0]
              if len(date_part) == 10 and date_part[4] == "-":
                  dates.add(date_part)

          for d in sorted(dates):
              sources = [
                  os.path.join("data", f"{d}.csv.gz"),
                  os.path.join("data", f"{d}.csv"),
                  os.path.join("/tmp/backup_data", f"{d}.csv"),
              ]
              target_gz = os.path.join("data", f"{d}.csv.gz")
              deduplicate_and_save(target_gz, sources)
              # 清理未壓縮的 .csv 避免佔空間
              raw_csv = os.path.join("data", f"{d}.csv")
              if os.path.exists(raw_csv):
                  os.remove(raw_csv)
          '
          
          # 4. 提交並推送回 GitHub
          git add data/
          git commit -m "data: $(date -u +'%Y-%m-%dT%H:%MZ')" || echo "No changes"
          git push
