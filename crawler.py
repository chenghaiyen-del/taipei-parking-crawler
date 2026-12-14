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

# 從 GitHub Secrets 安全讀取金鑰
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
    "Accept": "application/json"
}

def main():
    local_now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"=== 🔍 專案自我健康診斷啟動時間：{local_now} ===")
    
    # 1. 檢查 GitHub Secrets 保險箱是否成功讀取
    if not CLIENT_ID:
        print("❌【診斷失敗】GitHub 雲端電腦讀不到 TDX_CLIENT_ID！請確認 Settings 保險箱內名稱是否完全對齊。")
        return
    if not CLIENT_SECRET:
        print("❌【診斷失敗】GitHub 雲端電腦讀不到 TDX_CLIENT_SECRET！請確認 Settings 保險箱內名稱是否完全對齊。")
        return
    print("✅【保險箱檢查】成功！雲端環境變數已正確讀取。")

    # 忽略海外 SSL 安全憑證阻擋限制
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    # 2. 測試第一步：獲取 Token
    print("🛰️ 正在嘗試向交通部 TDX 驗證中心申請授權 Token...")
    auth_url = "https://transportdata.tw"
    auth_data = urllib.parse.urlencode({
        "grant_type": "client_credentials",
        "client_id": CLIENT_ID.strip(),
        "client_secret": CLIENT_SECRET.strip(),
    }).encode("utf-8")
    
    headers = CUSTOM_HEADERS.copy()
    headers["Content-Type"] = "application/x-www-form-urlencoded"
    
    token = None
    try:
        req = urllib.request.Request(auth_url, data=auth_data, headers=headers)
        with urllib.request.urlopen(req, context=ctx, timeout=20) as resp:
            res_json = json.loads(resp.read().decode("utf-8"))
            token = res_json.get("access_token")
            print("✅【TDX 授權成功】順利拿到 JWT 認證憑證！")
    except urllib.error.HTTPError as e:
        print(f"❌【TDX 驗證拒絕】伺服器回傳錯誤代碼：HTTP {e.code}")
        print(f"👉 說明：這代表你複製填入 Settings 的金鑰字元不對，或者多複製到了隱含的換行或空白！")
        return
    except Exception as e:
        print(f"❌【連線崩潰】連線失敗原因: {e}")
        return

    # 3. 測試第二步：拉取台北市車位
    print("🛰️ 正在向台北市停管處動態資料庫撈取即時車位數...")
    avail_url = f"https://transportdata.tw{int(time.time())}"
    
    req_headers = CUSTOM_HEADERS.copy()
    req_headers["Authorization"] = f"Bearer {token}"
    
    try:
        req = urllib.request.Request(avail_url, headers=req_headers)
        with urllib.request.urlopen(req, context=ctx, timeout=25) as resp:
            raw_payload = json.loads(resp.read().decode("utf-8"))
            print("✅【資料庫撈取成功】順利取得台北市核心 JSON 活數據！")
            
            # 解析數據節點
            data_list = raw_payload if isinstance(raw_payload, list) else raw_payload.get("ParkingAvailabilities", raw_payload.get("CarParkAvailabilities", []))
            
            out_filename = "taipei_parking_history_database.csv"
            file_exists = os.path.exists(out_filename)
            matched_records = []

            for item in data_list:
                official_name = ""
                cp_name_node = item.get("CarParkName", {})
                if isinstance(cp_name_node, dict):
                    official_name = cp_name_node.get("Zh_tw", "").strip()
                else:
                    official_name = str(cp_name_node).strip()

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

            if matched_records:
                with open(out_filename, "a", newline="", encoding="utf-8-sig") as f:
                    writer = csv.writer(f)
                    if not file_exists:
                        writer.writerow(["電腦紀錄時間", "研究場站簡稱", "設定對照完整名稱", "TDX系統原名", "場站官方代碼", "總格位數", "即時剩餘車位", "即時佔有率(%)", "政府端刷新時間"])
                    writer.writerows(matched_records)
                print(f"🎉【終極大成功】已將模糊匹配到的 {len(matched_records)} 筆活數據安全同步進 CSV 資料庫！")
            else:
                print("⚠️【匹配警告】雖然連線成功，但未能過濾出目標場站，請確認目前是否正好為資料庫維護時段。")
                
    except urllib.error.HTTPError as e:
        print(f"❌【API 路由錯誤】錯誤代碼：HTTP {e.code}")
        print("👉 說明：這代表台北市即時 API 路由目前有異動。")
    except Exception as e:
        print(f"❌【寫入資料庫異常】：{e}")

if __name__ == "__main__":
    main()
