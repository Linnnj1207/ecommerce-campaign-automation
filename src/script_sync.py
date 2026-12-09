"""把活動網頁「腳本修改紀錄」分頁裡、行銷最新「已確認」的分鏡，同步成 outputs/素材_YYYY-MM/腳本_Dxxxx.md。

為什麼需要：
- 活動網頁（Apps Script webSaveScript）把行銷改過／確認的腳本寫進試算表「腳本修改紀錄」分頁。
- creative_gen.py video 只讀本機的 腳本_Dxxxx.md，所以網頁上的修改原本不會進到影片（R24 落差）。
- 做影片前先呼叫 sync_script_from_sheet()，就會以試算表最新的「已確認」版本為準，和網頁顯示一致
  （網頁 webMergeScript_ 也是「試算表有修改紀錄就用它，否則用 AI 初稿」）。

讀取方式：沿用 master_sheet 的 LUMI_SHEET_ID（試算表需「知道連結的使用者可檢視」，與 master_sheet 第 3 種方式相同）。
讀不到試算表或沒有已確認紀錄 → 不動既有 md，照舊流程。
"""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import quote

import pandas as pd

from master_sheet import env, sheet_id_of

SCRIPT_TAB = "腳本修改紀錄"


def _latest_confirmed(pid: str, version: str = "") -> dict | None:
    import os
    sid = sheet_id_of(env("LUMI_SHEET_ID") or os.environ.get("LUMI_APPROVAL_SHEET_ID", "") or env("LUMI_APPROVAL_SHEET_ID") or "1gLm84Bk_iQtzSBE9yQAPc2iKM96GsvvOqMyq9qHd3Xc")
    if not sid:
        return None
    url = f"https://docs.google.com/spreadsheets/d/{sid}/gviz/tq?tqx=out:csv&sheet={quote(SCRIPT_TAB)}"
    try:
        df = pd.read_csv(url, dtype=str).fillna("")
    except Exception as e:  # 沒網路、分頁不存在、沒開共用
        print(f"  {pid}：讀不到「{SCRIPT_TAB}」（{e}），沿用本機腳本")
        return None
    df.columns = [str(c).strip() for c in df.columns]
    time_col = df.columns[0]  # 第一欄是「時間」（gviz 有時會把標題讀成空白）
    rows = df[(df["活動編號"].str.strip() == pid) & (df["狀態"].str.strip() == "已確認")]
    if version and "提案版本" in df.columns:
        same = rows[rows["提案版本"].str.strip() == version]
        rows = same if not same.empty else rows
    if rows.empty:
        return None
    last = rows.iloc[-1]  # 分頁是 appendRow，越下面越新
    try:
        scenes = json.loads(last["分鏡（JSON）"])
    except Exception:
        print(f"  {pid}：「{SCRIPT_TAB}」最新一筆分鏡 JSON 解析失敗，沿用本機腳本")
        return None
    return {"time": str(last[time_col]).strip(), "scenes": scenes, "note": str(last.get("說明", "")).strip()}


def sync_script_from_sheet(pid: str, name: str, path: Path, version: str = "") -> bool:
    """有更新就改寫 path 並回傳 True；沒有已確認紀錄或內容相同回傳 False。"""
    found = _latest_confirmed(pid, version)
    if not found or not found["scenes"]:
        return False
    cell = lambda s: str(s or "").replace("|", "／").replace("\n", " ").strip()
    rows = ["| " + " | ".join(cell(s.get(k)) for k in ("sec", "scene", "voice", "caption")) + " |\n" for s in found["scenes"]]
    note = f"> 分鏡由活動網頁「{SCRIPT_TAB}」同步（行銷確認時間 {found['time']}），要修改請到活動網頁改。\n"
    if path.exists():
        # 只換「狀態」與分鏡表格的資料列，其他段落（規格、主標、影片生成提示詞）原樣保留
        old = path.read_text(encoding="utf-8").splitlines(True)
        out, placed, in_table = [], False, False
        for line in old:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            is_row = line.lstrip().startswith("|") and len(cells) == 4 and cells[0] not in ("秒數", "---") and not set(cells[0]) <= set("-: ")
            if line.startswith("狀態："):
                out.append("狀態：已確認\n")
            elif line.startswith("> 分鏡由活動網頁"):
                continue
            elif is_row:
                if not placed:
                    out.extend(rows)
                    placed = True
            else:
                out.append(line)
        if not placed:
            out += ["\n| 秒數 | 畫面 | 旁白 | 字幕 |\n| --- | --- | --- | --- |\n"] + rows
        i = next((k for k, l in enumerate(out) if l.startswith("狀態：")), 0)
        out.insert(i + 1, "\n" + note)
        text = "".join(out).replace("\n\n\n", "\n\n")
    else:
        text = "".join([f"# {pid} {name}｜短影音腳本\n", "狀態：已確認\n", "\n" + note,
                        "\n| 秒數 | 畫面 | 旁白 | 字幕 |\n| --- | --- | --- | --- |\n"] + rows)
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return False
    path.write_text(text, encoding="utf-8")
    print(f"  {pid}：已依「{SCRIPT_TAB}」（{found['time']}）更新 {path.name}")
    return True
