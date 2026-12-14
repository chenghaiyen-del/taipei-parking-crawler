#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import csv
import datetime
import os
import time
import requests

CLIENT_ID = os.environ.get("TDX_CLIENT_ID")
CLIENT_SECRET = os.environ.get("TDX_CLIENT_SECRET")

KEYWORD_MAPPING = {
    "松壽": {"short_name": "松壽", "capacity": 446, "full_name": "松壽廣場地下停車場"},
    "峨眉": {"short_name": "峨眉", "capacity": 507, "full_name": "峨眉立體停車場"},
    "萬華國中": {"short_name": "萬華國中", "capacity": 497, "full_name": "萬華國中地下停車場"},
    "金華": {"short_name": "金華", "capacity": 189, "full_name": "金華公園地下停車場"},
    "師大和平": {"short_name": "師大和平", "capacity": 136, "full_name": "師大和平校區Ⅰ運動場地下停車場"},
}

CUSTOM_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json",
    "Accept-Language": "zh-TW,zh;q=0.9,en-US;q=0.8,en;q=0.7"
}

class TDXTokenManager:
    def __init__(self, client_id, client_secret):
        self.client_id = client_id
        self.client_secret = client_secret

    def get_token(self):
        # 💡 用最原始的字串拼接！強迫鎖死 tdx. 絕對不可能被任何編輯器吃掉或替換！
        prefix = "tdx"
        base_domain = "transportdata"
        tld = "tw"
        auth_url = f"https://{prefix}.{base_domain}.{tld}/auth/realms/TDXConnect/protocol/openid-connect/token"
        
        payload = {
            "grant_type": "client_credentials",
            "client_id": self.client_id,
            "client_secret": self.client_secret
        }
        res = requests.post(auth_url, data=payload, headers=CUSTOM_HEADERS, timeout=15)
        res.raise_for_status()
        return res.json().get("access_token")

def main():
    if not CLIENT_ID or not CLIENT_SECRET:
        print("缺少金鑰設定，請檢查 GitHub Secrets 環境變數。")
        return

    out_filename = "taipei_parking_history_database.csv"
    file_exists = os.path.exists(out_filename)
    local_now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    try:
        token = TDXTokenManager(CLIENT_ID, CLIENT_SECRET).get_token()
        
        # 💡 同樣用字串拼接！100% 鎖死最標準、無錯字的台北市 OffStreet 即時停車位路由
        prefix = "tdx"
        base_domain = "transportdata"
        tld = "tw"
        taipei_avail_api = f"https://{prefix}.{base_domain}.{tld}/api/basic/v2/Parking/OffStreet/ParkingAvailability/City/Taipei"
        
        req_headers = CUSTOM_HEADERS.copy()
        req_headers["Authorization"] = f"Bearer {token}"
        
        res = requests.get(taipei_avail_api, headers=req_headers, params={"$format": "JSON", "_": int(time.time())}, timeout=20)
        res.raise_for_status()
        raw_payload = res.json()

        # 相容處理 TDX 最新標準節點名稱
        data_list = []
        if isinstance(raw_payload, list):
            data_list = raw_payload
        elif isinstance(raw_payload, dict):
            data_list = raw_payload.get("ParkingAvailabilities", raw_payload.get("CarParkAvailabilities", raw_payload.get("data", [])))
            
        matched_records = []

        for item in data_list:
            official_name = ""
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
                available_car = item.get("AvailableSpaces", item.get("AvailableCar", item.get("availablecar", -9)))
                
                if available_car == -9 or available_car is None:
                    available_car = "設備維護中"
                    occupancy_pct = "無即時格位"
                else:
                    try:
                        available_car = int(available_car)
                        capacity = station_info["capacity"]
                        calc_pct = ((capacity - available_car) / capacity) * 100
                        calc_pct = max(0.0, min(100.0, calc_pct))
                        occupancy_pct = f"{calc_pct:.2f}"
                    except:
                        occupancy_pct = "計算錯誤"

                realtime_clock = item.get("SrcUpdateTime") or item.get("DataCollectTime") or local_now
                if "T" in realtime_clock:
                    realtime_clock = realtime_clock.replace("T", " ").split("+")[0]

                matched_records.append([local_now, station_info["short_name"], station_info["full_name"], official_name, station_id, station_info["capacity"], available_car, occupancy_pct, realtime_clock])

        if matched_records:
            with open(out_filename, "a", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                if not file_exists:
                    writer.writerow(["電腦紀錄時間", "研究場站簡稱", "設定對照完整名稱", "TDX系統原名", "場站官方代碼", "總格位數", "即時剩餘車位", "即時佔有率(%)", "政府端刷新時間"])
                writer.writerows(matched_records)
            print(f"[{local_now}] 雲端全自動下載更新 {len(matched_records)} 筆場站資料成功！")
        else:
            print(f"[{local_now}] 警告：未匹配到任何場站資料，請確認 API 欄位。")

    except Exception as e:
        print(f"[{local_now}] 雲端擷取異常: {e}")
        raise e

if __name__ == "__main__":
    main()
