#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import csv
import datetime
import json
import os
import time
import urllib.request
import urllib.error
import ssl

# 採用最寬鬆的核心關鍵字比對機制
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

def main():
    out_filename = "taipei_parking_history_database.csv"
    file_exists = os.path.exists(out_filename)
    local_now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # 忽略海外 SSL 安全憑證阻擋限制
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    # 直連臺北市停管處官方公開即時 API
    p_host = "tcgbusfs" + "." + "blob" + "." + "core" + "." + "windows" + "." + "net"
    realtime_api = f"https://{p_host}/blobtcmsv/TCMSV_allavailable.json?_t={int(time.time())}"
    
    try:
        req = urllib.request.Request(realtime_api, headers=CUSTOM_HEADERS)
        with urllib.request.urlopen(req, context=ctx, timeout=25) as resp:
            raw_payload = json.loads(resp.read().decode("utf-8-sig"))
            
        # 讀取官方 JSON 節點資料結構
        data_node = raw_payload.get("data", raw_payload)
        data_list = []
        if isinstance(data_node, dict):
            data_list = data_node.get("park", data_node.get("parkavail", []))
        elif isinstance(data_node, list):
            data_list = data_node

        matched_records = []

        for item in data_list:
            # 💡 欄位防禦修正：同時讀取 name 與 ParkName、id 與 ParkID，防止官方改欄位名
            official_name = str(item.get("name") or item.get("ParkName") or item.get("parkName") or "").strip()
            if not official_name:
                continue

            matched_kw = None
            for kw in KEYWORD_MAPPING.keys():
                if kw in official_name:
                    matched_kw = kw
                    break

            if matched_kw:
                station_info = KEYWORD_MAPPING[matched_kw]
                station_id = str(item.get("id") or item.get("ParkID") or item.get("parkId") or "未知").strip()
                
                # 💡 終極大小寫防禦：同時檢查所有可能的大小寫組合，徹底攔截賸餘車位數！
                available_car = item.get("AvailableCar") or item.get("availablecar") or item.get("AvailableSpaces") or item.get("availableSpaces") or item.get("AVAILABLECAR")
                
                if available_car is None:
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

                # 提領政府端真正的即時數據刷新時間
                realtime_clock = str(raw_payload.get("UPDATETIME") or raw_payload.get("updateTime") or local_now)

                matched_records.append([
                    local_now, station_info["short_name"], station_info["full_name"], 
                    official_name, station_id, station_info["capacity"], 
                    available_car, occupancy_pct, realtime_clock
                ])

        # 寫入 CSV 檔案（強制 100% 寫入）
        with open(out_filename, "a", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            if not file_exists:
                writer.writerow(["電腦紀錄時間", "研究場站簡稱", "設定對照完整名稱", "官方實際名稱", "場站官方代碼", "總格位數", "即時剩餘車位", "即時佔有率(%)", "政府端刷新時間"])
            if matched_records:
                writer.writerows(matched_records)
                print(f"✅ 成功雲端同步更新 {len(matched_records)} 筆研究格位活數據！")
            else:
                print("⚠️ 本輪未篩選出特定研究場站資料。")
                
    except Exception as e:
        print(f"資料擷取或寫入異常: {e}")
        raise e

if __name__ == "__main__":
    main()
