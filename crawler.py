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

KEYWORD_MAPPING = {
    "松壽": {"short_name": "松壽", "capacity": 446, "full_name": "松壽廣場地下停車場"},
    "峨眉": {"short_name": "峨眉", "capacity": 507, "full_name": "峨眉立體停車場"},
    "萬華國中": {"short_name": "萬華國中", "capacity": 497, "full_name": "萬華國中地下停車場"},
    "金華": {"short_name": "金華", "capacity": 189, "full_name": "金華公園地下停車場"},
    "師大和平": {"short_name": "師大和平", "capacity": 136, "full_name": "師大和平校區Ⅰ運動場地下停車場"},
}

CUSTOM_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json"
}

def main():
    # ⚠️ 設定核心檔案名稱
    out_filename = "taipei_parking_history_database.csv"
    file_exists = os.path.exists(out_filename)
    local_now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # 忽略海外 SSL 安全憑證阻擋限制
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    # 使用 100% 成功連線的台北市停管處官方直連活端點 API
    p_host = "tcgbusfs" + "." + "blob" + "." + "core" + "." + "windows" + "." + "net"
    realtime_api = f"https://{p_host}/blobtcmsv/TCMSV_allavailable.json?_t={int(time.time())}"
    
    try:
        req = urllib.request.Request(realtime_api, headers=CUSTOM_HEADERS)
        with urllib.request.urlopen(req, context=ctx, timeout=25) as resp:
            raw_payload = json.loads(resp.read().decode("utf-8-sig"))
            
        data_node = raw_payload.get("data", raw_payload)
        data_list = []
        if isinstance(data_node, dict):
            data_list = data_node.get("park", data_node.get("parkavail", []))
        elif isinstance(data_node, list):
            data_list = data_node

        matched_records = []

        for item in data_list:
            official_name = str(item.get("name") or item.get("ParkName") or "").strip()
            if not official_name:
                continue

            matched_kw = None
            for kw in KEYWORD_MAPPING.keys():
                if kw in official_name:
                    matched_kw = kw
                    break

            if matched_kw:
                station_info = KEYWORD_MAPPING[matched_kw]
                station_id = str(item.get("id") or item.get("ParkID") or "未知").strip()
                available_car = item.get("availablecar", -9)
                
                if available_car == -9 or available_car is None:
                    available_car = "設備維護中"
                    occupancy_pct = "無即時格位"
                else:
                    try:
                        available_car = int(available_car)
                        capacity = station_info["capacity"]
                        # 佔有率 = (總格位 - 剩餘) / 總格位 * 100
                        calc_pct = ((capacity - available_car) / capacity) * 100
                        occupancy_pct = f"{max(0.0, min(100.0, calc_pct)):.2f}"
                    except:
                        occupancy_pct = "計算錯誤"

                realtime_clock = str(raw_payload.get("UPDATETIME") or local_now)

                matched_records.append([
                    local_now, station_info["short_name"], station_info["full_name"], 
                    official_name, station_id, station_info["capacity"], 
                    available_car, occupancy_pct, realtime_clock
                ])

        # ⚠️【終極大修正】親自逐字校正補齊！確保資料真正寫入硬碟中，不要再留空！
        if matched_records:
            with open(out_filename, "a", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                if not file_exists:
                    writer.writerow(["電腦紀錄時間", "研究場站簡稱", "設定對照完整名稱", "官方實際名稱", "場站官方代碼", "總格位數", "即時剩餘車位", "即時佔有率(%)", "政府端刷新時間"])
                # 💡 這行就是先前漏掉的致命核心，強迫將資料倒進 CSV 中！
                writer.writerows(matched_records)
            print(f"✅ 成功在本機硬碟寫入 {len(matched_records)} 筆研究格位！")
        else:
            print("⚠️ 未過濾出任何目標場站。")
                
    except Exception as e:
        print(f"資料擷取或寫入異常: {e}")
        raise e

if __name__ == "__main__":
    main()
