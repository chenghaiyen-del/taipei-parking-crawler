#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
臺北市觀光商圈研究場站｜TDX 路外停車場即時車位擷取 v3（建議修正版）

與 crawler.py 的主要差異：
1. 以「場站代碼 CarParkID」白名單比對，不再用名稱關鍵字（舊版會把「萬華車站」「Times和平東路」等
   13 座非研究場站一起抓進來，且套用錯誤的總格位數）。
2. 原始值照實保存：AvailableSpaces 原始值、TDX 回傳的 TotalSpaces、更新時間、ServiceStatus 等
   另存欄位；數值欄位不寫入中文字，缺值留空，另以 status 欄標記原因。
3. 不再把佔有率夾在 0–100%；超出範圍照實記錄並標記 out_of_range，留待清理階段處理。
4. 支援 --loop：單次執行內每 N 秒擷取一次、持續 M 分鐘（搭配 GitHub Actions 每 6 小時觸發一次，
   可得到穩定的 1 分鐘間隔，且不受排程延遲影響）。
5. API 整批失敗時也寫一列 status=fetch_failed，讓資料缺口看得見。
6. 每天一個 CSV（data/YYYY-MM-DD.csv），避免單一檔案無限長大。

注意：本程式未在 TDX 實際連線測試過，第一次執行請先用 --once 檢查輸出欄位。
"""
import argparse
import csv
import datetime as dt
import json
import os
import time
from zoneinfo import ZoneInfo

import requests

TZ = ZoneInfo("Asia/Taipei")
AUTH_URL = "https://tdx.transportdata.tw/auth/realms/TDXConnect/protocol/openid-connect/token"
AVAIL_URL = "https://tdx.transportdata.tw/api/basic/v1/Parking/OffStreet/ParkingAvailability/City/Taipei"

# 研究場站白名單（代碼取自 2026-12-15 TDX 實際回傳；capacity_ref 為論文設定值，僅作對照）
STATIONS = {
    "TPE0070": {"short_name": "松壽", "district": "信義", "capacity_ref": 446},
    "TPE0006": {"short_name": "峨眉", "district": "西門町", "capacity_ref": 507},
    "TPE0690": {"short_name": "萬華國中", "district": "西門町", "capacity_ref": 497},
    "TPE0086": {"short_name": "金華公園", "district": "永康", "capacity_ref": 189},
    "TPE0066": {"short_name": "師大和平I", "district": "永康", "capacity_ref": 136},
}

HEADER = [
    "poll_time",          # 本程式擷取時間（台北時間）
    "car_park_id", "short_name", "district", "tdx_name",
    "capacity_ref",       # 論文設定總格位
    "tdx_total_spaces",   # TDX 回傳總格位（若有）
    "available_raw",      # AvailableSpaces 原始值（可能為 -9、空值）
    "available",          # 清理後數值；無效時留空
    "occupancy_pct",      # 以 capacity_ref 計算；無效時留空
    "src_update_time",    # 政府端 SrcUpdateTime
    "data_collect_time",  # TDX DataCollectTime
    "service_status", "full_status", "charge_status",
    "availabilities_json",  # 各車種分項原始資料（如有）
    "status",             # ok / missing_value / out_of_range / not_returned / fetch_failed
]


class TDXClient:
    def __init__(self, client_id, client_secret):
        if not client_id or not client_secret:
            raise ValueError("缺少 TDX_CLIENT_ID / TDX_CLIENT_SECRET")
        self.client_id = client_id.strip()
        self.client_secret = client_secret.strip()
        self.token = None
        self.token_expiry = 0.0

    def _get_token(self):
        if self.token and time.time() < self.token_expiry - 300:
            return self.token
        res = requests.post(AUTH_URL, data={
            "grant_type": "client_credentials",
            "client_id": self.client_id,
            "client_secret": self.client_secret,
        }, timeout=15)
        res.raise_for_status()
        body = res.json()
        self.token = body["access_token"]
        self.token_expiry = time.time() + int(body.get("expires_in", 3600))
        return self.token

    def fetch(self):
        res = requests.get(
            AVAIL_URL,
            headers={"Authorization": f"Bearer {self._get_token()}", "Accept": "application/json"},
            params={"$format": "JSON"},
            timeout=20,
        )
        res.raise_for_status()
        payload = res.json()
        if isinstance(payload, list):
            return payload
        return payload.get("ParkingAvailabilities", [])


def _name(item):
    node = item.get("CarParkName", "")
    return (node.get("Zh_tw", "") if isinstance(node, dict) else str(node)).strip()


def _int_or_none(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def build_rows(items, poll_time):
    by_id = {it.get("CarParkID"): it for it in items}
    rows = []
    for cid, info in STATIONS.items():
        base = [poll_time, cid, info["short_name"], info["district"]]
        it = by_id.get(cid)
        if it is None:
            rows.append(base + ["", info["capacity_ref"], "", "", "", "", "", "", "", "", "", "", "not_returned"])
            continue
        raw = it.get("AvailableSpaces")
        avail = _int_or_none(raw)
        cap = info["capacity_ref"]
        if avail is None or avail < 0:          # -9、-1、None 等一律視為缺值
            status, avail_out, occ = "missing_value", "", ""
        elif avail > cap:
            status, avail_out, occ = "out_of_range", avail, f"{(cap - avail) / cap * 100:.2f}"
        else:
            status, avail_out, occ = "ok", avail, f"{(cap - avail) / cap * 100:.2f}"
        rows.append(base + [
            _name(it), cap, it.get("TotalSpaces", ""), "" if raw is None else raw,
            avail_out, occ,
            it.get("SrcUpdateTime", ""), it.get("DataCollectTime", ""),
            it.get("ServiceStatus", ""), it.get("FullStatus", ""), it.get("ChargeStatus", ""),
            json.dumps(it.get("Availabilities", []), ensure_ascii=False),
            status,
        ])
    return rows


def append_rows(rows, out_dir, now):
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"{now:%Y-%m-%d}.csv")
    new = not os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        if new:
            w.writerow(HEADER)
        w.writerows(rows)
    return path


def poll_once(client, out_dir):
    now = dt.datetime.now(TZ)
    poll_time = now.strftime("%Y-%m-%d %H:%M:%S")
    try:
        rows = build_rows(client.fetch(), poll_time)
    except Exception as e:  # 整批失敗也留紀錄
        print(f"[{poll_time}] 擷取失敗：{e}")
        rows = [[poll_time, cid, s["short_name"], s["district"], "", s["capacity_ref"]]
                + [""] * 10 + ["fetch_failed"] for cid, s in STATIONS.items()]
    path = append_rows(rows, out_dir, now)
    ok = sum(r[-1] == "ok" for r in rows)
    print(f"[{poll_time}] 寫入 {len(rows)} 列（ok={ok}）→ {path}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="只擷取一次")
    ap.add_argument("--loop", action="store_true", help="持續擷取")
    ap.add_argument("--interval", type=int, default=60, help="擷取間隔秒數（預設 60）")
    ap.add_argument("--minutes", type=int, default=350, help="--loop 持續分鐘數（預設 350，小於 GitHub 6 小時上限）")
    ap.add_argument("--out", default="data", help="輸出資料夾")
    args = ap.parse_args()

    client = TDXClient(os.environ.get("TDX_CLIENT_ID"), os.environ.get("TDX_CLIENT_SECRET"))
    if not args.loop:
        poll_once(client, args.out)
        return
    end = time.time() + args.minutes * 60
    while time.time() < end:
        t0 = time.time()
        poll_once(client, args.out)
        time.sleep(max(0, args.interval - (time.time() - t0)))


if __name__ == "__main__":
    main()

