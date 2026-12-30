#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
臺北市觀光商圈研究場站｜TDX 路外停車場即時車位擷取 v3.1.1（對齊 v3.1 17 欄位修正版）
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
STATIC_URL = "https://tdx.transportdata.tw/api/basic/v1/Parking/OffStreet/CarPark/City/Taipei"
AVAIL_URL = "https://tdx.transportdata.tw/api/basic/v1/Parking/OffStreet/ParkingAvailability/City/Taipei"

# 研究場站白名單（5 座研究場站；capacity_ref 為基準總格位）
STATIONS = {
    "TPE0070": {"short_name": "松壽", "district": "信義", "capacity_ref": 446},
    "TPE0006": {"short_name": "峨眉", "district": "西門町", "capacity_ref": 507},
    "TPE0690": {"short_name": "萬華國中", "district": "西門町", "capacity_ref": 497},
    "TPE0086": {"short_name": "金華公園", "district": "永康", "capacity_ref": 189},
    "TPE0066": {"short_name": "師大和平I", "district": "永康", "capacity_ref": 136},
}

# 與 crawler_v3.1 完全一致的 17 個欄位
HEADER = [
    "poll_time",            # 本程式擷取時間（台北時間）
    "car_park_id", "short_name", "district", "tdx_name",
    "capacity_ref",         # 研究基準總格位
    "tdx_total_spaces",     # TDX 回傳總格位（即時或靜態表）
    "available_raw",        # AvailableSpaces 原始值（可能為 -9、空值）
    "available",            # 清理後數值；無效時留空
    "occupancy_pct",        # 以 capacity_ref 計算；無效時留空（不截斷 0–100%）
    "src_update_time",      # 政府端 SrcUpdateTime
    "data_collect_time",    # TDX DataCollectTime
    "service_status", "full_status", "charge_status",
    "availabilities_json",  # 各車種分項原始資料（如有）
    "status",               # ok / missing_value / out_of_range / not_returned / fetch_failed
]


class TDXClient:
    def __init__(self, client_id: str, client_secret: str):
        if not client_id or not client_secret:
            raise ValueError("缺少 TDX_CLIENT_ID / TDX_CLIENT_SECRET")
        self.client_id = client_id.strip()
        self.client_secret = client_secret.strip()
        self.token = None
        self.token_expiry = 0.0

    def _get_token(self) -> str:
        if self.token and time.time() < self.token_expiry - 300:
            return self.token
        res = requests.post(
            AUTH_URL,
            data={
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
            },
            timeout=30,
        )
        res.raise_for_status()
        body = res.json()
        self.token = body["access_token"]
        self.token_expiry = time.time() + int(body.get("expires_in", 3600))
        return self.token

    def fetch_json(self, url: str):
        res = requests.get(
            url,
            headers={
                "Authorization": f"Bearer {self._get_token()}",
                "Accept": "application/json",
                "Accept-Encoding": "gzip",
            },
            params={"$format": "JSON"},
            timeout=30,
        )
        res.raise_for_status()
        return res.json()

    def fetch_static_map(self) -> dict:
        payload = self.fetch_json(STATIC_URL)
        parks = payload.get("CarParks", payload) if isinstance(payload, dict) else payload
        mapping = {}
        for item in parks:
            cid = item.get("CarParkID")
            if cid in STATIONS:
                mapping[cid] = {
                    "name": _name(item),
                    "total_spaces": item.get("TotalSpaces", ""),
                }
        return mapping

    def fetch_avail(self):
        payload = self.fetch_json(AVAIL_URL)
        if isinstance(payload, list):
            return payload, ""
        return payload.get("ParkingAvailabilities", []), payload.get("SrcUpdateTime", "")


def _name(item) -> str:
    node = item.get("CarParkName", "")
    return (node.get("Zh_tw", "") if isinstance(node, dict) else str(node)).strip()


def _int_or_none(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def build_rows(items, static_map: dict, poll_time: str, top_src_update: str = ""):
    by_id = {it.get("CarParkID"): it for it in items}
    rows = []
    for cid, info in STATIONS.items():
        base = [poll_time, cid, info["short_name"], info["district"]]
        st = static_map.get(cid, {})
        it = by_id.get(cid)
        if it is None:
            rows.append(base + [
                st.get("name", ""), info["capacity_ref"], st.get("total_spaces", ""),
                "", "", "", "", "", "", "", "", "", "not_returned"
            ])
            continue

        raw = it.get("AvailableSpaces")
        avail = _int_or_none(raw)
        cap = info["capacity_ref"]
        if avail is None or avail < 0:
            status, avail_out, occ = "missing_value", "", ""
        elif avail > cap:
            status, avail_out, occ = "out_of_range", avail, f"{(cap - avail) / cap * 100:.2f}"
        else:
            status, avail_out, occ = "ok", avail, f"{(cap - avail) / cap * 100:.2f}"

        tdx_name = _name(it) or st.get("name", "")
        tdx_total = it.get("TotalSpaces")
        if tdx_total is None or tdx_total == "":
            tdx_total = st.get("total_spaces", "")

        rows.append(base + [
            tdx_name,
            cap,
            tdx_total,
            "" if raw is None else raw,
            avail_out,
            occ,
            it.get("SrcUpdateTime") or top_src_update,
            it.get("DataCollectTime", ""),
            it.get("ServiceStatus", ""),
            it.get("FullStatus", ""),
            it.get("ChargeStatus", ""),
            json.dumps(it.get("Availabilities", []), ensure_ascii=False),
            status,
        ])
    return rows


def append_rows(rows, out_dir: str, now: dt.datetime) -> str:
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"{now:%Y-%m-%d}.csv")
    new = not os.path.exists(path) or os.path.getsize(path) == 0
    with open(path, "a", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        if new:
            w.writerow(HEADER)
        w.writerows(rows)
    return path


def poll_once(client: TDXClient, static_map: dict, out_dir: str):
    now = dt.datetime.now(TZ)
    poll_time = now.strftime("%Y-%m-%d %H:%M:%S")
    try:
        items, top_src_update = client.fetch_avail()
        rows = build_rows(items, static_map, poll_time, top_src_update)
    except Exception as e:
        print(f"[{poll_time}] 擷取失敗：{e}")
        rows = [
            [poll_time, cid, s["short_name"], s["district"],
             static_map.get(cid, {}).get("name", ""), s["capacity_ref"],
             static_map.get(cid, {}).get("total_spaces", "")]
            + [""] * 9 + ["fetch_failed"]
            for cid, s in STATIONS.items()
        ]
    path = append_rows(rows, out_dir, now)
    ok = sum(r[-1] == "ok" for r in rows)
    print(f"[{poll_time}] 寫入 {len(rows)} 列（ok={ok}）→ {path}")


def main():
    ap = argparse.ArgumentParser(description="Taipei Parking Crawler v3.1.1")
    ap.add_argument("--once", action="store_true", help="只擷取一次")
    ap.add_argument("--loop", action="store_true", help="持續擷取")
    ap.add_argument("--interval", type=int, default=60, help="擷取間隔秒數（預設 60）")
    ap.add_argument("--minutes", type=int, default=350, help="--loop 持續分鐘數（預設 350）")
    ap.add_argument("--out", default="data", help="輸出資料夾")
    args = ap.parse_args()

    client = TDXClient(os.environ.get("TDX_CLIENT_ID"), os.environ.get("TDX_CLIENT_SECRET"))
    try:
        static_map = client.fetch_static_map()
        print(f"成功載入 {len(static_map)} 處指定停車場靜態基本資料")
    except Exception as e:
        print(f"[警告] 靜態基本資料載入失敗，將僅使用即時資料：{e}")
        static_map = {}

    if not args.loop:
        poll_once(client, static_map, args.out)
        return

    end = time.time() + args.minutes * 60
    while time.time() < end:
        t0 = time.time()
        poll_once(client, static_map, args.out)
        sleep_sec = max(0, args.interval - (time.time() - t0))
        if time.time() + sleep_sec >= end:
            break
        time.sleep(sleep_sec)


if __name__ == "__main__":
    main()
