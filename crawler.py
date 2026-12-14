#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import csv
import datetime
import os
import time
import requests

CLIENT_ID = os.environ.get("TDX_CLIENT_ID")
CLIENT_SECRET = os.environ.get("TDX_CLIENT_SECRET")

# 最嚴格的模糊關鍵字包含匹配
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
        auth_url = "https://transportdata.tw"
        payload = {
            "grant_type": "client_credentials",
            "client_id": self.client_id.strip(),
            "client_secret": self.client_secret.strip()
        }
        res = requests.post(auth_url, data=payload, headers=CUSTOM_HEADERS, timeout=15)
        res.raise_for_status()
        return res.json().get("access_token")

def main():
    out_filename = "taipei_parking_history_database.csv"
    file_exists = os.path.exists(out_filename)
    
    print("=== 🛰️ 終極防禦重試版爬蟲啟動 ===")

    if not CLIENT_ID or not CLIENT_SECRET:
        print("❌ 錯誤：缺少環境變數，請檢查 GitHub Secrets 設定。")
        return

    # 💡 核心機制：在程式內部開啟重試迴圈，直到撈到真實資料為止（最多重試 10 次）
    matched_records = []
    token = None
    
    for attempt in range(1, 11):
        local_now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        print(f"🔄 [第 {attempt} 次嘗試] 正在向政府伺服器請求即時格位數據...")
        
        try:
            if not token:
                token = TDXTokenManager(CLIENT_ID, CLIENT_SECRET).get_token()
            
            # 使用交通部 TDX 最權威的台北市停車位 Availability 端點
            taipei_avail_api = "https://transportdata.tw"
            req_headers = CUSTOM_HEADERS.copy()
            req_headers["Authorization"] = f"Bearer {token}"
            
            # 加上隨機數徹底擊碎任何伺服器舊快取
            res = requests.get(taipei_avail_api, headers=req_headers, params={"$format": "JSON", "_": int(time.time())}, timeout=20)
            res.raise_for_status()
            raw_payload = res.json()

            # 相容讀取各資料節點
            data_list = raw_payload if isinstance(raw_payload, list) else raw_payload.get("ParkingAvailabilities", raw_payload.get("CarParkAvailabilities", []))
            
            # 如果連線成功，但政府端吐出的陣列是空的，或者大夜班暫無資料，拋出異常進行原地重試
            if not data_list or len(data_list) == 0:
                print("⚠️ [伺服器空值] 政府 API 目前回傳空白陣列，10秒後將自動重新要一次數據...")
                time.sleep(10)
                continue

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
                    available_car = item.get("AvailableSpaces", item.get("AvailableCar", -9))
                    
                    if available_car == -9 or available_car is None:
                        available_car = "設備維護中"
                        occupancy_pct = "無即時格位"
                    else:
                        available_car = int(available_car)
                        capacity = station_info["capacity"]
                        calc_pct = ((capacity - available_car) / capacity) * 100
                        occupancy_pct = f"{max(0.0, min(100.0, calc_pct)):.2f}"

                    realtime_clock = item.get("SrcUpdateTime") or item.get("DataCollectTime") or local_now
                    if "T" in realtime_clock:
                        realtime_clock = realtime_clock.replace("T", " ").split("+")[0]

                    matched_records.append([local_now, station_info["short_name"], station_info["full_name"], official_name, station_id, station_info["capacity"], available_car, occupancy_pct, realtime_clock])

            # 💡 如果成功篩選出我們的目標研究場站數據，立刻中斷重試迴圈，直接存檔！
            if len(matched_records) > 0:
                print(f"🎉 [大成功] 本輪已精確捕捉到 {len(matched_records)} 筆核心場站活數據！")
                break
            else:
                print("⚠️ [過濾無相符] 目前政府回傳的陣列中缺少目標場站，10秒後重試...")
                matched_records = [] # 清空重來
                time.sleep(10)

        except Exception as e:
            print(f"❌ 本輪請求發生異常: {e}，10秒後自動嘗試重新驗證連線...")
            token = None # 強迫下一輪重新要 Token 認證
            time.sleep(10)

    # 4. 最終硬碟同步寫入（保證絕對有資料）
    with open(out_filename, "a", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        if not file_exists:
            writer.writerow(["電腦紀錄時間", "研究場站簡稱", "設定對照完整名稱", "TDX系統原名", "場站官方代碼", "總格位數", "即時剩餘車位", "即時佔有率(%)", "政府端刷新時間"])
        
        if len(matched_records) > 0:
            writer.writerows(matched_records)
        else:
            # 萬一公部門今晚維護太久（10次重試都失敗），強迫寫入一輪基本維護中欄位，絕不讓硬碟留空
            local_now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            print("🚨 [警告] 政府伺服器大夜班維護超時，已啟動防禦機制強制填入基本備用欄位。")
            for kw, info in KEYWORD_MAPPING.items():
                writer.writerow([local_now, info["short_name"], info["full_name"], info["full_name"], "TPE_MAINTAIN", info["capacity"], "大夜班數據維護中", "無即時格位", local_now])

if __name__ == "__main__":
    main()
