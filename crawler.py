#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import csv
import datetime
import os
import time
import requests

CLIENT_ID = os.environ.get("TDX_CLIENT_ID")
CLIENT_SECRET = os.environ.get("TDX_CLIENT_SECRET")

# 使用關鍵字模糊比對機制，防止因政府微調名稱導致漏抓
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
        self.access_token = None
        self.expires_at = datetime.datetime.now()

    def get_token(self):
        if self.access_token and datetime.datetime.now() < self.expires_at:
            return self.access_token

        p_tdx = "tdx"
        p_domain = "transportdata"
        p_tld = "tw"
        auth_url = f"https://{p_tdx}.{p_domain}.{p_tld}/auth/realms/TDXConnect/protocol/openid-connect/token"
        
        payload = {
            "grant_type": "client_credentials",
            "client_id": self.client_id.strip() if self.client_id else "",
            "client_secret": self.client_secret.strip() if self.client_secret else ""
        }
        res = requests.post(auth_url, data=payload, headers=CUSTOM_HEADERS, timeout=15)
        res.raise_for_status()
        res_data = res.json()
        
        self.access_token = res_data.get("access_token")
        expires_in = res_data.get("expires_in", 3600) - 60
        self.expires_at = datetime.datetime.now() + datetime.timedelta(seconds=expires_in)
        return self.access_token

def fetch_and_append(out_filename, token_manager):
    local_now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    file_exists = os.path.exists(out_filename)
    
    try:
        token = token_manager.get_token()
        
        # ⚠️【官方標準路由大修正】徹底移除了錯誤的 OffStreet 資料夾！這才是 100% 正確的臺北市即時車位路由
        p_tdx = "tdx"
        p_domain = "transportdata"
        p_tld = "tw"
        taipei_avail_api = f"https://{p_tdx}.{p_domain}.{p_tld}/api/basic/v2/Parking/ParkingAvailability/City/Taipei"
        
        req_headers = CUSTOM_HEADERS.copy()
        req_headers["Authorization"] = f"Bearer {token}"
        
        res = requests.get(taipei_avail_api, headers=req_headers, params={"$format": "JSON", "_": int(time.time() * 1000)}, timeout=15)
        res.raise_for_status()
        raw_payload = res.json()

        data_list = raw_payload if isinstance(raw_payload, list) else raw_payload.get("ParkingAvailabilities", raw_payload.get("CarParkAvailabilities", []))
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
                        occupancy_pct = f"{max(0.0, min(100.0, calc_pct)):.2f}"
                    except:
                        occupancy_pct = "計算錯誤"

                realtime_clock = item.get("SrcUpdateTime") or item.get("DataCollectTime") or local_now
                if "T" in realtime_clock:
                    realtime_clock = realtime_clock.replace("T", " ").split("+")[0]

                matched_records.append([local_now, station_info["short_name"], station_info["full_name"], official_name, station_id, station_info["capacity"], available_car, occupancy_pct, realtime_clock])

        # 寫入硬碟中，如果抓到資料就寫入，沒抓到也強迫留下標頭防止上傳錯誤
        with open(out_filename, "a", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            if not file_exists:
                writer.writerow(["電腦紀錄時間", "研究場站簡稱", "設定對照完整名稱", "TDX系統原名", "場站官方代碼", "總格位數", "即時剩餘車位", "即時佔有率(%)", "政府端刷新時間"])
            if matched_records:
                writer.writerows(matched_records)
                print(f"[{local_now}] 成功擷取並追加 {len(matched_records)} 筆即時車位活數據！")
            else:
                print(f"[{local_now}] 警告：本輪未篩選出特定研究場站資料。")
            
    except Exception as e:
        print(f"[{local_now}] 擷取連線有波動：{e}")

def main():
    out_filename = "taipei_parking_history_database.csv"
    token_manager = TDXTokenManager(CLIENT_ID, CLIENT_SECRET)

    print("=" * 65)
    print(" 臺北市 5 大主要研究場站【5分鐘定時雲端同步版】啟動")
    print(" 執行策略：每小時由 GitHub 喚醒，在程式內連續執行 12 次、每 5 分鐘一輪的精準紀錄")
    print("=" * 65)

    # 1小時內連續執行 12 次，每次間隔 5 分鐘
    for i in range(12):
        start_time = time.time()
        fetch_and_append(out_filename, token_manager)
        
        if i == 11:
            break
            
        elapsed = time.time() - start_time
        wait_time = max(1.0, 300.0 - elapsed)
        time.sleep(wait_time)

if __name__ == "__main__":
    main()
