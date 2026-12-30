import argparse
import csv
import os
import time
from datetime import datetime, timedelta, timezone
import requests

AUTH_URL = "https://" + "tdx.transportdata.tw/auth/realms/TDXConnect/protocol/openid-connect/token"
STATIC_URL = "https://" + "tdx.transportdata.tw/api/basic/v1/Parking/OffStreet/CarPark/City/Taipei?$format=JSON"
AVAIL_URL = "https://" + "tdx.transportdata.tw/api/basic/v1/Parking/OffStreet/ParkingAvailability/City/Taipei?$format=JSON"

TW_TZ = timezone(timedelta(hours=8))

# 指定擷取的場站代碼白名單
TARGET_IDS = {
    "TPE0070",  # 松壽
    "TPE0006",  # 峨眉
    "TPE0690",  # 萬華國中
    "TPE0086",  # 金華公園
    "TPE0066",  # 師大和平I
}

CSV_HEADERS = [
    "poll_time",
    "car_park_id",
    "car_park_name",
    "total_spaces",
    "available_raw",
    "occupied_est",
    "occupancy_pct",
    "service_status",
    "charge_status",
    "data_collect_time",
    "src_update_time",
    "update_time",
]


class TDXClient:
    def __init__(self, client_id: str, client_secret: str):
        self.client_id = client_id
        self.client_secret = client_secret
        self.token = None
        self.expires_at = 0

    def get_token(self) -> str:
        if self.token and time.time() < self.expires_at - 60:
            return self.token

        resp = requests.post(
            AUTH_URL,
            data={
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
            },
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
        self.token = data["access_token"]
        self.expires_at = time.time() + int(data.get("expires_in", 86400))
        return self.token

    def fetch_json(self, url: str):
        headers = {
            "authorization": f"Bearer {self.get_token()}",
            "Accept-Encoding": "gzip",
        }
        resp = requests.get(url, headers=headers, timeout=30)
        resp.raise_for_status()
        return resp.json()


def build_static_map(static_data) -> dict:
    parks = static_data.get("CarParks", static_data) if isinstance(static_data, dict) else static_data
    mapping = {}
    for item in parks:
        cid = item.get("CarParkID")
        if not cid or cid not in TARGET_IDS:
            continue
        name = (
            item.get("CarParkName", {}).get("Zh_tw", "")
            if isinstance(item.get("CarParkName"), dict)
            else str(item.get("CarParkName", ""))
        )
        total = item.get("TotalSpaces")
        mapping[cid] = {
            "name": name,
            "total_spaces": total,
        }
    return mapping


def poll_once(client: TDXClient, static_map: dict, out_dir: str):
    now_tw = datetime.now(TW_TZ)
    poll_time_str = now_tw.strftime("%Y-%m-%d %H:%M:%S")
    date_str = now_tw.strftime("%Y-%m-%d")

    avail_data = client.fetch_json(AVAIL_URL)
    avails = avail_data.get("ParkingAvailabilities", avail_data) if isinstance(avail_data, dict) else avail_data
    src_update = avail_data.get("SrcUpdateTime", "") if isinstance(avail_data, dict) else ""
    update_time = avail_data.get("UpdateTime", "") if isinstance(avail_data, dict) else ""

    os.makedirs(out_dir, exist_ok=True)
    csv_path = os.path.join(out_dir, f"{date_str}.csv")
    file_exists = os.path.exists(csv_path) and os.path.getsize(csv_path) > 0

    rows_to_write = []
    for item in avails:
        cid = item.get("CarParkID", "")
        if cid not in TARGET_IDS:
            continue

        info = static_map.get(cid, {})
        name = info.get("name") or (
            item.get("CarParkName", {}).get("Zh_tw", "")
            if isinstance(item.get("CarParkName"), dict)
            else str(item.get("CarParkName", ""))
        )
        total = item.get("TotalSpaces") if item.get("TotalSpaces") is not None else info.get("total_spaces")
        avail_raw = item.get("AvailableSpaces")

        occupied_est = ""
        occupancy_pct = ""
        if isinstance(total, (int, float)) and total > 0 and isinstance(avail_raw, (int, float)) and avail_raw >= 0:
            occ = max(0, total - avail_raw)
            occupied_est = occ
            occupancy_pct = round((occ / total) * 100, 2)

        rows_to_write.append([
            poll_time_str,
            cid,
            name,
            total if total is not None else "",
            avail_raw if avail_raw is not None else "",
            occupied_est,
            occupancy_pct,
            item.get("ServiceStatus", ""),
            item.get("ChargeStatus", ""),
            item.get("DataCollectTime", ""),
            item.get("SrcUpdateTime", src_update),
            item.get("UpdateTime", update_time),
        ])

    with open(csv_path, "a", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        if not file_exists:
            writer.writerow(CSV_HEADERS)
        writer.writerows(rows_to_write)

    print(f"[{poll_time_str}] 已寫入 {len(rows_to_write)} 筆資料至 {csv_path}")


def main():
    parser = argparse.ArgumentParser(description="Taipei Parking Crawler v3")
    parser.add_argument("--loop", action="store_true", help="啟用持續輪詢模式")
    parser.add_argument("--interval", type=int, default=60, help="每次擷取間隔秒數")
    parser.add_argument("--minutes", type=int, default=350, help="總執行分鐘數")
    parser.add_argument("--out", type=str, default="data", help="輸出資料夾路徑")
    args = parser.parse_args()

    client_id = os.environ.get("TDX_CLIENT_ID")
    client_secret = os.environ.get("TDX_CLIENT_SECRET")
    if not client_id or not client_secret:
        raise RuntimeError("請設定環境變數 TDX_CLIENT_ID 與 TDX_CLIENT_SECRET")

    client = TDXClient(client_id, client_secret)
    static_data = client.fetch_json(STATIC_URL)
    static_map = build_static_map(static_data)
    print(f"成功載入 {len(static_map)} 處指定停車場靜態基本資料")

    if not args.loop:
        poll_once(client, static_map, args.out)
        return

    end_time = time.time() + args.minutes * 60
    while time.time() < end_time:
        loop_start = time.time()
        try:
            poll_once(client, static_map, args.out)
        except Exception as e:
            print(f"[警告] 本次擷取失敗：{e}")

        elapsed = time.time() - loop_start
        sleep_sec = max(1, args.interval - elapsed)
        if time.time() + sleep_sec >= end_time:
            break
        time.sleep(sleep_sec)


if __name__ == "__main__":
    main()
