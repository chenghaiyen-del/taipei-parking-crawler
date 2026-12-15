#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import csv
import datetime
import os
import requests

CLIENT_ID = os.environ.get("TDX_CLIENT_ID")
CLIENT_SECRET = os.environ.get("TDX_CLIENT_SECRET")

# 使用模糊關鍵字包含比對，只要政府名稱內含關鍵字就絕對捕捉
KEYWORD_MAPPING = {
    "松壽": {"short_name": "松壽", "capacity": 446, "full_name": "松壽廣場地下停車場"},
    "峨眉": {"short_name": "峨眉", "capacity": 507, "full_name": "峨眉立體停車場"},
    "萬華": {"short_name": "萬華國中", "capacity": 497, "full_name": "萬華國中地下停車場"},
    "金華": {"short_name": "金華", "capacity": 189, "full_name": "金華公園地下停車場"},
    "和平": {"short_name": "師大和平", "capacity": 136, "full_name": "師大和平校區Ⅰ運動場地下停車場"},
}

CUSTOM_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json"
}

class TDXTokenManager:
    def __init__(self, client_id, client_secret):
        self.client_id = client_id
        self.client_secret = client_secret

    def get_token(self):
        if not self.client_id or not self.client_secret:
            raise ValueError("找不到 TDX_CLIENT_ID 或 TDX_CLIENT_SECRET，請檢查 GitHub Secrets 設定。")

        auth_url = "https://tdx.transportdata.tw/auth/realms/TDXConnect/protocol/openid-connect/token"
        payload = {
            "grant_type": "client_credentials",
            "client_id": self.client_id.strip(),
            "client_secret": self.client_secret.strip(),
        }
        res = requests.post(auth_url, data=payload, headers=CUSTOM_HEADERS, timeout=15)
        if not res.ok:
            print(f"Token 取得失敗，狀態碼: {res.status_code}, 回應: {res.text}")
        res.raise_for_status()
        return res.json().get("access_token")

def main():
    out_filename = "taipei_parking_history_database.csv"
    file_exists = os.path.exists(out_filename)

    # 強迫將美國雲端機房的時區（UTC）加上 8 小時，精確對齊台灣時間
    taiwan_now = datetime.datetime.utcnow() + datetime.timedelta(hours=8)
    local_now = taiwan_now.strftime("%Y-%m-%d %H:%M:%S")

    try:
        token = TDXTokenManager(CLIENT_ID, CLIENT_SECRET).get_token()

        # 【已修正】改為 v1 路外停車場 (OffStreet) 正確端點
        taipei_avail_api = "https://tdx.transportdata.tw/api/basic/v1/Parking/OffStreet/ParkingAvailability/City/Taipei"

        req_headers = CUSTOM_HEADERS.copy()
        req_headers["Authorization"] = f"Bearer {token}"

        # 【已修正】移除多餘的 "_" 時間戳記參數
        res = requests.get(
            taipei_avail_api,
            headers=req_headers,
            params={"$format": "JSON"},
            timeout=20,
        )
        if not res.ok:
            print(f"API 請求失敗，狀態碼: {res.status_code}, 回應: {res.text}")
        res.raise_for_status()
        raw_payload = res.json()

        data_list = raw_payload if isinstance(raw_payload, list) else raw_payload.get("ParkingAvailabilities", [])
        print(f"本次 API 共回傳 {len(data_list)} 筆停車場資料")
        matched_records = []

        for item in data_list:
            cp_name_node = item.get("CarParkName", {})
            if isinstance(cp_name_node, dict):
                official_name = cp_name_node.get("Zh_tw", "").strip()
            else:
                official_name = str(cp_name_node).strip()

            if not official_name:
                continue

            matched_kw = None
            for kw in KEYWORD_MAPPING.keys():
                if kw in official_name:
                    matched_kw = kw
                    break

            if matched_kw:
                station_info = KEYWORD_MAPPING[matched_kw]
                station_id = item.get("CarParkID", "未知")
                available_car = item.get("AvailableSpaces", item.get("AvailableCar", -9))

                if available_car == -9 or available_car is None:
                    available_car = "設備維護中"
                    occupancy_pct = "無即時格位"
                else:
                    try:
                        available_car = int(available_car)
                        capacity = station_info["capacity"]
                        calc_pct = ((capacity - available_car) / capacity) * 100
                        occupancy_pct = f"{max(0.0, min(100.0, calc_pct)):.2f}"
                    except Exception:
                        occupancy_pct = "計算錯誤"

                realtime_clock = item.get("SrcUpdateTime") or item.get("DataCollectTime") or local_now
                if "T" in realtime_clock:
                    realtime_clock = realtime_clock.replace("T", " ").split("+")[0]

                matched_records.append([
                    local_now,
                    station_info["short_name"],
                    station_info["full_name"],
                    official_name,
                    station_id,
                    station_info["capacity"],
                    available_car,
                    occupancy_pct,
                    realtime_clock,
                ])

        with open(out_filename, "a", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            if not file_exists:
                writer.writerow([
                    "電腦紀錄時間", "研究場站簡稱", "設定對照完整名稱", "TDX系統原名",
                    "場站官方代碼", "總格位數", "即時剩餘車位", "即時佔有率(%)", "政府端刷新時間"
                ])

            if matched_records:
                writer.writerows(matched_records)
                print(f"✅ 成功雲端同步更新 {len(matched_records)} 筆真實車位數據！")
            else:
                print("⚠️ 本次未比對到任何目標停車場，請確認關鍵字設定。")

    except Exception as e:
        print(f"雲端擷取異常: {e}")
        raise e

if __name__ == "__main__":
    main()
