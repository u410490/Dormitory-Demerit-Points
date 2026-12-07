import re
import time
import threading
import tkinter as tk
from tkinter import messagebox, scrolledtext
from pathlib import Path
import gspread

# ================= 設定區 =================
CREDENTIALS_PATH = Path(__file__).resolve().parent.parent / 'credentials.json.json'
SPREADSHEET_URL = 'https://docs.google.com/spreadsheets/d/1sPgNCngk6sH3Tn2AEqdt-g_VVWSCdmOAQ51gvF1Vqd4/edit?usp=sharing'

# 每次把手機備忘錄複製貼到這三個雙引號中間
RAW_TEXT = """
11/5遲出
1205-1
"""
# ==========================================

def save_inputs_to_script(new_url, new_text):
    """將視窗輸入的網址與記點名單，自動寫回目前這支 .py 程式碼檔案中"""
    script_path = Path(__file__).resolve()
    content = script_path.read_text(encoding='utf-8')

    # 安全跳脫字元，避免名單內有特殊符號影響語法
    safe_url = new_url.replace("\\", "\\\\").replace("'", "\\'")
    safe_text = new_text.replace("\\", "\\\\").replace('"""', '\\"\\"\\"')

    # 取代原本程式碼設定區的 SPREADSHEET_URL 與 RAW_TEXT
    content = re.sub(
        r"SPREADSHEET_URL = '.*?'",
        lambda _: f"SPREADSHEET_URL = '{safe_url}'",
        content,
        count=1
    )
    content = re.sub(
        r'RAW_TEXT = """[\s\S]*?"""',
        lambda _: f'RAW_TEXT = """\n{safe_text}\n"""',
        content,
        count=1
    )
    script_path.write_text(content, encoding='utf-8')

def log_message(msg):
    """讓提示訊息【同時】顯示在終端機與視窗畫面中"""
    print(msg)  # 1. 印在 VS Code 終端機
    # 2. 同步更新到視窗畫面下方的紀錄框
    root.after(0, lambda: _append_to_gui(msg))

def _append_to_gui(msg):
    log_box.config(state='normal')
    log_box.insert(tk.END, msg + '\n')
    log_box.see(tk.END)
    log_box.config(state='disabled')

def run_automation(spreadsheet_url, raw_text):
    """執行 Google 試算表讀取與寫入邏輯"""
    try:
        root.after(0, lambda: run_btn.config(state='disabled', text='⏳ 正在寫入程式並執行中...'))

        # 先將網址與名單寫回 .py 程式碼中保存
        save_inputs_to_script(spreadsheet_url, raw_text)
        log_message("💾 已自動將網址與記點名單寫入程式碼保存！")
        log_message("🔄 正在連線到 Google 試算表...")

        gc = gspread.service_account(filename=str(CREDENTIALS_PATH))
        spreadsheet = gc.open_by_url(spreadsheet_url)

        # 1. 一次讀取所有工作表（分頁）的完整資料與現有紀錄
        bed_map = {}
        all_sheets = spreadsheet.worksheets()

        for ws in all_sheets:
            all_values = ws.get_all_values()
            if not all_values:
                continue

            row1 = all_values[0]
            for col_idx, raw_val in enumerate(row1, start=1):
                val = raw_val.strip()
                if not val:
                    continue

                is_empty = '(空)' in val
                clean_bed = val.replace('(空)', '').strip()
                existing_events = set()

                # 掃描「違規事項(col_idx)」現有資料與空白列
                pos_row = 4
                while pos_row - 1 < len(all_values) and len(all_values[pos_row - 1]) >= col_idx:
                    cell_text = all_values[pos_row - 1][col_idx - 1].strip()
                    if cell_text == '':
                        break
                    existing_events.add(cell_text)
                    pos_row += 1

                # 掃描「公差銷點(col_idx+2)」現有資料與空白列
                neg_col = col_idx + 2
                neg_row = 4
                while neg_row - 1 < len(all_values) and len(all_values[neg_row - 1]) >= neg_col:
                    cell_text = all_values[neg_row - 1][neg_col - 1].strip()
                    if cell_text == '':
                        break
                    existing_events.add(cell_text)
                    neg_row += 1

                bed_map[clean_bed] = {
                    'ws': ws,
                    'base_col': col_idx,
                    'is_empty': is_empty,
                    'pos_next_row': pos_row,
                    'neg_next_row': neg_row,
                    'existing_events': existing_events
                }

        log_message(f"🔍 掃描完成！共在「{spreadsheet.title}」的 {len(all_sheets)} 個分頁中找到 {len(bed_map)} 個床號。")

        # 2. 依照「空行」把備忘錄切割成多個區塊
        blocks = raw_text.strip().split('\n\n')
        success_count = 0
        skip_count = 0

        for block in blocks:
            lines = [line.strip() for line in block.strip().split('\n') if line.strip()]
            if len(lines) < 2:
                continue

            header = lines[0]
            raw_targets = lines[1:]

            # 3. 解析日期、事由與點數
            date_match = re.match(r'^(\d+/\d+)\s*(.+)$', header)
            if date_match:
                date_str = date_match.group(1)
                rest_str = date_match.group(2)
            else:
                date_str = ""
                rest_str = header

            point_match = re.search(r'\*(-?\d+)', rest_str)
            if point_match:
                points = int(point_match.group(1))
                reason = re.sub(r'\*-?\d+', '', rest_str).strip()
            else:
                points = 1
                reason = rest_str.strip()

            event_text = f"{date_str} {reason}".strip()

            # 4. 展開目標名單（個人床號 vs 全寢房號）
            final_beds = []
            for target in raw_targets:
                if '-' in target:
                    final_beds.append(target)
                else:
                    room_beds = [
                        b for b, info in bed_map.items()
                        if b.startswith(f"{target}-") and not info['is_empty']
                    ]
                    if room_beds:
                        log_message(f"🏠 [全寢自動展開] {target} -> {', '.join(room_beds)}")
                        final_beds.extend(room_beds)
                    else:
                        log_message(f"⚠️ 找不到房號 [{target}] 的任何非空床位，跳過紀錄：{event_text} ({points})")

            # 5. 逐一寫入對應的格子（含防重複檢查）
            for bed in final_beds:
                if bed not in bed_map:
                    log_message(f"⚠️ 找不到床號 [{bed}]，跳過紀錄：{event_text} ({points})")
                    continue

                info = bed_map[bed]

                if event_text in info['existing_events']:
                    log_message(f"⏭️ [重複跳過] [{bed}] 已有紀錄：{event_text}")
                    skip_count += 1
                    continue

                target_ws = info['ws']
                base_col = info['base_col']

                if info['is_empty']:
                    log_message(f"❗ 注意：[{bed}] 在表格中標記為 (空)，但仍已為您填入！")

                if points >= 0:
                    target_col = base_col
                    next_row = info['pos_next_row']
                    info['pos_next_row'] += 1
                else:
                    target_col = base_col + 2
                    next_row = info['neg_next_row']
                    info['neg_next_row'] += 1

                start_cell = gspread.utils.rowcol_to_a1(next_row, target_col)
                end_cell = gspread.utils.rowcol_to_a1(next_row, target_col + 1)
                target_ws.update(
                    range_name=f"{start_cell}:{end_cell}",
                    values=[[event_text, points]]
                )

                info['existing_events'].add(event_text)
                success_count += 1
                log_message(f"✅ 已填入 [{target_ws.title}] 的 [{bed}] -> {event_text} | {points} 點 ({start_cell}:{end_cell})")

                time.sleep(0.5)

        summary = f"🎉 全部處理完成！成功寫入 {success_count} 筆，重複跳過 {skip_count} 筆。"
        log_message(summary)
        root.after(0, lambda: messagebox.showinfo("完成", summary))

    except Exception as e:
        err_msg = f"❌ 發生錯誤：{e}"
        log_message(err_msg)
        root.after(0, lambda: messagebox.showerror("執行錯誤", f"執行過程中發生錯誤：\n{e}"))
    finally:
        root.after(0, lambda: run_btn.config(state='normal', text='🚀 開始執行'))

def on_submit():
    url = url_entry.get().strip()
    text = text_box.get("1.0", tk.END).strip()

    if not url:
        messagebox.showwarning("提醒", "請先輸入 Google 試算表網址！")
        return
    if not text:
        messagebox.showwarning("提醒", "請先貼上記點名單內容！")
        return

    log_box.config(state='normal')
    log_box.delete("1.0", tk.END)
    log_box.config(state='disabled')

    threading.Thread(target=run_automation, args=(url, text), daemon=True).start()

# ================= 建立視窗介面 =================
root = tk.Tk()
root.title("偉記點 - 宿舍記點自動填表工具")
root.geometry("640x680")
root.configure(padx=15, pady=15)

# 1. 網址輸入格子（自動帶入目前程式碼中的 SPREADSHEET_URL）
tk.Label(root, text="1️⃣ 請輸入 Google 試算表網址：", font=("微軟正黑體", 11, "bold")).pack(anchor="w")
url_entry = tk.Entry(root, font=("Consolas", 10))
url_entry.insert(0, SPREADSHEET_URL)
url_entry.pack(fill="x", pady=(5, 15))

# 2. 記點名單輸入格子（自動帶入目前程式碼中的 RAW_TEXT）
tk.Label(root, text="2️⃣ 請貼上記點名單（手機備忘錄內容）：", font=("微軟正黑體", 11, "bold")).pack(anchor="w")
text_box = scrolledtext.ScrolledText(root, height=12, font=("微軟正黑體", 10))
text_box.insert("1.0", RAW_TEXT.strip())
text_box.pack(fill="both", expand=True, pady=(5, 15))

# 3. 執行按鈕
run_btn = tk.Button(
    root,
    text="🚀 開始執行",
    font=("微軟正黑體", 12, "bold"),
    bg="#1a73e8",
    fg="white",
    height=2,
    cursor="hand2",
    command=on_submit
)
run_btn.pack(fill="x", pady=(0, 15))

# 4. 執行進度顯示框（與終端機同步）
tk.Label(root, text="📋 執行狀態與紀錄（與終端機同步顯示）：", font=("微軟正黑體", 10, "bold")).pack(anchor="w")
log_box = scrolledtext.ScrolledText(root, height=9, font=("微軟正黑體", 9), state='disabled', bg="#f5f5f5")
log_box.pack(fill="both", expand=True, pady=(5, 0))

root.mainloop()
