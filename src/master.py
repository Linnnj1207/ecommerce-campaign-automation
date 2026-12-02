"""⓪ 活動主檔：每檔活動一列，提案 → 審核 → 優惠碼 → 素材 → 成效都記在同一列。

主檔放在 Google Sheets（行銷、主管、n8n 的 LINE 審核流程都看同一份）；
沒有網路、還沒設定、或指定 --source csv 時，改讀 data/提案_<月份>_AI草稿.csv（離線備援），
run_all.py 照常可以跑。

設定（不含任何金鑰）：config/sheets.toml
金鑰檔放本機 secrets/（已排除，不會上傳 GitHub），路徑也可以用環境變數指定。

指令：
    python src/master.py check                    檢查能不能連上試算表
    python src/master.py init                     建立「活動主檔」分頁、表頭、審核狀態下拉選單
    python src/master.py push --month 2026-12     把離線 CSV 上傳到試算表（第一次搬家用）
    python src/master.py pull --month 2026-12     把試算表最新內容存回離線 CSV
    python src/master.py status --month 2026-12   看每檔活動走到哪一步

其他程式的用法：
    from master import open_master
    m = open_master("2026-12")          # 自動：試算表可用就用，否則用 CSV
    props = m.load()                    # DataFrame，全部是字串
    m.update({"D261202": {"優惠碼": "lumi雙享"}})
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from common import CONF, DATA, ROOT, load_config

TW = timezone(timedelta(hours=8))
KEY = "提案編號"
STATUSES = ["草稿", "待審", "審核通過", "退回"]
LOCKED = {"待審", "審核通過"}  # 重新產生提案時不覆蓋（主管正在看或已核准）

# 追蹤欄位放前面，一眼看到每檔活動走到哪；提案內容與毛利試算放後面
TRACKING = [
    KEY, "月份", "版本", "活動名稱",
    "審核狀態", "主管意見", "送審時間", "審核人", "審核時間",
    "優惠類型", "開始日", "結束日",
    "優惠碼", "優惠碼狀態", "可否與自動折扣併用",
    "素材狀態", "素材資料夾",
    "碼使用次數", "碼業績", "碼淨毛利", "成效月份",
    "最後更新", "最後更新者",
]
CONTENT = [
    "對象", "優惠內容", "門檻", "代碼關鍵字", "投放平台", "主標", "副標",
    "毛利燈號", "最慘毛利率", "毛利試算", "系統檢核",
    "排版色系參考", "模特參考", "發想依據",
    *[f"組合{k}{s}" for k in (1, 2, 3)
      for s in ("", "_原價", "_實付", "_成本", "_毛利", "_毛利率", "_最慘疊加毛利率")],
    "最慘情境", "併用自動折扣最慘毛利率",
]
COLUMNS = TRACKING + CONTENT
# 提案內容欄位：重新產生提案時這些變了才算新版本
VERSIONED = ["活動名稱", "優惠類型", "開始日", "結束日"] + CONTENT[:7] + ["排版色系參考", "模特參考"]


def now() -> str:
    return datetime.now(TW).strftime("%Y-%m-%d %H:%M")


def csv_path(month: str) -> Path:
    return DATA / f"提案_{month}_AI草稿.csv"


def month_of(pid: str) -> str:
    m = re.match(r"D(\d{2})(\d{2})", str(pid))
    return f"20{m[1]}-{m[2]}" if m else ""


def to_cell(v):
    """寫進試算表的值：整數轉數字（可加總），其餘維持文字（日期、百分比不被自動轉格式）。"""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    s = str(v)
    return int(s) if re.fullmatch(r"-?\d{1,12}", s) and not s.startswith("0") else s


def col_letter(n: int) -> str:
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


# ============================================================
# 合併規則（試算表與 CSV 共用）
# ============================================================

def merge_proposals(existing: pd.DataFrame, new: pd.DataFrame, who: str = "提案引擎"
                    ) -> tuple[list[dict], list[str]]:
    """把新產生的提案併入主檔，回傳要寫入的列與說明。

    - 同編號是「待審／審核通過」：不覆蓋，新提案改用下一個空號
    - 同編號是「草稿／退回」：內容有變就覆蓋、版本 +1、狀態回到草稿（R05：退回改完再送審）
    - 新編號：版本 1、草稿
    """
    rows = {r[KEY]: r for r in existing.to_dict("records")} if len(existing) else {}
    taken = set(rows)
    sig = lambda r: tuple(str(r.get(c, "")) for c in VERSIONED)  # noqa: E731
    seen = {sig(r): pid for pid, r in rows.items()}
    out, notes = [], []
    for r in new.to_dict("records"):
        r = {k: "" if pd.isna(v) else str(v) for k, v in r.items()}
        pid, old = r[KEY], rows.get(r[KEY])
        if sig(r) in seen:
            if seen[sig(r)] != pid:
                notes.append(f"{pid}「{r.get('活動名稱')}」與主檔 {seen[sig(r)]} 內容相同，不重複新增")
            continue  # 內容沒變，不動
        if old is not None and old.get("審核狀態") in LOCKED:
            prefix, n = pid[:-2], int(pid[-2:])
            while f"{prefix}{n:02d}" in taken:
                n += 1
            notes.append(f"{pid} 已是「{old['審核狀態']}」不覆蓋，新提案改編為 {prefix}{n:02d}")
            pid = r[KEY] = f"{prefix}{n:02d}"
            old = None
        taken.add(pid)
        r.update({"月份": month_of(pid), "最後更新": now(), "最後更新者": who})
        if old is None:
            r.update({"版本": "1", "審核狀態": "草稿"})
        elif any(str(old.get(c, "")) != r.get(c, "") for c in VERSIONED if c in r):
            v = int(old.get("版本") or 1) + 1
            r.update({"版本": str(v), "審核狀態": "草稿", "主管意見": old.get("主管意見", "")})
            notes.append(f"{pid} 內容更新為第 {v} 版（原狀態「{old.get('審核狀態')}」→ 草稿）")
        else:
            continue
        out.append(r)
    return out, notes


# ============================================================
# 後端：Google Sheets
# ============================================================

class SheetTable:
    """以第一列為表頭、以「提案編號」為主鍵的工作表。只寫有變動的欄位，不動其他人加的欄位。"""

    def __init__(self, ws):
        self.ws = ws

    def _grid(self):
        values = self.ws.get_all_values()
        header = values[0] if values else []
        return header, values[1:]

    def ensure_header(self) -> list[str]:
        header, _ = self._grid()
        missing = [c for c in COLUMNS if c not in header]
        if missing:
            header = header + missing
            self.ws.update(values=[header], range_name=f"A1:{col_letter(len(header))}1")
        return header

    def read(self) -> pd.DataFrame:
        header, rows = self._grid()
        if not header:
            return pd.DataFrame(columns=COLUMNS)
        rows = [r + [""] * (len(header) - len(r)) for r in rows if any(c.strip() for c in r)]
        df = pd.DataFrame([r[:len(header)] for r in rows], columns=header, dtype=str)
        df = df.loc[:, [c for c in df.columns if c]]  # 沒有表頭的欄忽略
        return df

    def upsert(self, rows: list[dict]):
        if not rows:
            return
        header = self.ensure_header()
        _, data = self._grid()
        index = {r[header.index(KEY)]: i + 2 for i, r in enumerate(data) if len(r) > header.index(KEY)}
        cells, append = [], []
        for row in rows:
            row = {k: v for k, v in row.items() if k in header}
            if row[KEY] in index:
                n = index[row[KEY]]
                for k, v in row.items():
                    a1 = f"{col_letter(header.index(k) + 1)}{n}"
                    cells.append({"range": a1, "values": [[to_cell(v)]]})
            else:
                append.append([to_cell(row.get(c, "")) for c in header])
        if cells:
            self.ws.batch_update(cells, value_input_option="RAW")
        if append:
            self.ws.append_rows(append, value_input_option="RAW", table_range="A1")


def sheet_settings() -> dict:
    path = CONF / "sheets.toml"
    s = load_config("sheets.toml") if path.exists() else {}
    s = {"spreadsheet_id": "", "worksheet": "活動主檔", "auth": "service_account",
         "service_account_file": "secrets/google_service_account.json",
         "oauth_client_file": "secrets/google_oauth_client.json",
         "oauth_token_file": "secrets/google_oauth_token.json", **s}
    # 環境變數優先（方便 n8n 橋接或不同電腦）
    s["spreadsheet_id"] = os.environ.get("LUMI_SHEET_ID", s["spreadsheet_id"]).strip()
    s["auth"] = os.environ.get("LUMI_SHEET_AUTH", s["auth"]).strip()
    s["service_account_file"] = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", s["service_account_file"])
    for k in ("service_account_file", "oauth_client_file", "oauth_token_file"):
        p = Path(s[k]).expanduser()
        s[k] = p if p.is_absolute() else ROOT / p
    return s


def sheet_id_from(text: str) -> str:
    m = re.search(r"/spreadsheets/d/([A-Za-z0-9_-]+)", text)
    return m[1] if m else text


def open_worksheet(create: bool = False):
    import gspread  # 只有用到試算表才需要安裝

    s = sheet_settings()
    if not s["spreadsheet_id"]:
        raise RuntimeError("config/sheets.toml 還沒填 spreadsheet_id")
    if s["auth"] == "oauth":
        if not s["oauth_client_file"].exists():
            raise RuntimeError(f"找不到 OAuth 用戶端檔：{s['oauth_client_file'].relative_to(ROOT)}")
        gc = gspread.oauth(credentials_filename=str(s["oauth_client_file"]),
                           authorized_user_filename=str(s["oauth_token_file"]))
    else:
        if not s["service_account_file"].exists():
            raise RuntimeError(f"找不到服務帳戶金鑰：{s['service_account_file']}")
        gc = gspread.service_account(filename=str(s["service_account_file"]))
    book = gc.open_by_key(sheet_id_from(s["spreadsheet_id"]))
    try:
        return book.worksheet(s["worksheet"])
    except gspread.WorksheetNotFound:
        if not create:
            raise RuntimeError(f"試算表裡沒有「{s['worksheet']}」分頁，請先執行 python src/master.py init")
        return book.add_worksheet(s["worksheet"], rows=200, cols=len(COLUMNS))


# ============================================================
# 對外介面
# ============================================================

class Master:
    """mode = "sheets" 或 "csv"。CSV 模式只有提案引擎會寫檔；其他回寫在離線時略過並提示。"""

    def __init__(self, month: str, mode: str, path: Path | None = None, table: SheetTable | None = None,
                 who: str = ""):
        self.month, self.mode, self.path, self.table = month, mode, path, table
        self.who = who or Path(sys.argv[0]).stem

    @property
    def label(self) -> str:
        if self.mode == "sheets":
            return f"Google Sheets「{sheet_settings()['worksheet']}」"
        return str(self.path.relative_to(ROOT) if self.path.is_relative_to(ROOT) else self.path)

    def _all(self) -> pd.DataFrame:
        if self.mode == "sheets":
            return self.table.read()
        if not self.path.exists():
            return pd.DataFrame(columns=[KEY, "審核狀態"])
        return pd.read_csv(self.path, encoding="utf-8-sig", dtype=str).fillna("")

    def load(self) -> pd.DataFrame:
        df = self._all().fillna("")
        if self.mode == "sheets" and len(df):
            months = df["月份"].where(df["月份"] != "", df[KEY].map(month_of))
            df = df[months == self.month].reset_index(drop=True)
        return df

    def upsert_proposals(self, new: pd.DataFrame) -> list[str]:
        """提案引擎寫入新提案（見 merge_proposals）。"""
        existing = self.load()
        rows, notes = merge_proposals(existing, new, self.who)
        if not rows:
            return notes
        if self.mode == "sheets":
            self.table.upsert(rows)
        else:
            merged = {r[KEY]: r for r in existing.to_dict("records")}
            for r in rows:
                merged[r[KEY]] = {**merged.get(r[KEY], {}), **r}
            df = pd.DataFrame(list(merged.values()))
            # 既有 CSV 的欄位順序不變，新欄位接在後面
            order = list(existing.columns) if len(existing.columns) > 2 else [c for c in COLUMNS if c in df.columns]
            df = df[[c for c in order if c in df.columns] + [c for c in df.columns if c not in order]]
            self.path.parent.mkdir(parents=True, exist_ok=True)
            df.sort_values(KEY).to_csv(self.path, index=False, encoding="utf-8-sig")
        return notes

    def update(self, changes: dict[str, dict]) -> int:
        """回寫追蹤欄位：{提案編號: {欄位: 值}}。只改有變的欄位。回傳改了幾列。"""
        if not changes:
            return 0
        if self.mode != "sheets":
            print(f"（離線模式：{len(changes)} 檔活動的狀態沒有回寫到試算表）")
            return 0
        current = {r[KEY]: r for r in self._all().fillna("").to_dict("records")}  # 編號跨月份唯一
        rows = []
        for pid, fields in changes.items():
            old = current.get(pid)
            if old is None:
                continue
            diff = {k: v for k, v in fields.items() if str(old.get(k, "")) != str(v)}
            if diff:
                rows.append({KEY: pid, **diff, "最後更新": now(), "最後更新者": self.who})
        self.table.upsert(rows)
        if rows:
            print(f"已回寫活動主檔：{len(rows)} 檔（{'、'.join(r[KEY] for r in rows)}）")
        return len(rows)


def open_master(month: str, source: str = "auto", path: str | Path | None = None) -> Master:
    """source：auto（預設，試算表可用就用）、sheets（一定要用試算表）、csv（離線）。
    指定 path 時一律用該 CSV（舊用法 --proposals）。環境變數 LUMI_OFFLINE=1 等同 csv。"""
    if path:
        p = Path(path)
        return Master(month, "csv", p if p.is_absolute() else ROOT / p)
    if os.environ.get("LUMI_OFFLINE") == "1":
        source = "csv"
    if source != "csv":
        configured = bool(sheet_settings()["spreadsheet_id"])
        if source == "sheets" or configured:
            try:
                return Master(month, "sheets", table=SheetTable(open_worksheet()))
            except Exception as e:
                if source == "sheets":
                    raise
                print(f"⚠ 連不上活動主檔試算表（{e}），改用離線 CSV：{csv_path(month).relative_to(ROOT)}")
    return Master(month, "csv", csv_path(month))


def add_source_arg(ap: argparse.ArgumentParser):
    ap.add_argument("--source", choices=["auto", "sheets", "csv"], default="auto",
                    help="活動主檔來源：auto（預設，有設定試算表就用）、sheets、csv（離線）")


# ============================================================
# 指令
# ============================================================

def cmd_init():
    ws = open_worksheet(create=True)
    t = SheetTable(ws)
    header = t.ensure_header()
    sid = ws.id
    status_col = header.index("審核狀態")
    reqs = [
        {"updateSheetProperties": {"properties": {"sheetId": sid, "gridProperties": {
            "frozenRowCount": 1, "frozenColumnCount": 4}}, "fields": "gridProperties(frozenRowCount,frozenColumnCount)"}},
        {"repeatCell": {"range": {"sheetId": sid, "startRowIndex": 0, "endRowIndex": 1},
                        "cell": {"userEnteredFormat": {"textFormat": {"bold": True},
                                                       "backgroundColor": {"red": 1, "green": 0.95, "blue": 0.7}}},
                        "fields": "userEnteredFormat(textFormat,backgroundColor)"}},
        {"setDataValidation": {
            "range": {"sheetId": sid, "startRowIndex": 1, "startColumnIndex": status_col,
                      "endColumnIndex": status_col + 1},
            "rule": {"condition": {"type": "ONE_OF_LIST", "values": [{"userEnteredValue": v} for v in STATUSES]},
                     "strict": True, "showCustomUi": True}}},
    ]
    colors = {"草稿": (0.93, 0.93, 0.93), "待審": (1, 0.95, 0.75), "審核通過": (0.8, 0.94, 0.8), "退回": (0.98, 0.8, 0.8)}
    for i, (v, (r, g, b)) in enumerate(colors.items()):
        reqs.append({"addConditionalFormatRule": {"index": i, "rule": {
            "ranges": [{"sheetId": sid, "startRowIndex": 1, "startColumnIndex": status_col,
                        "endColumnIndex": status_col + 1}],
            "booleanRule": {"condition": {"type": "TEXT_EQ", "values": [{"userEnteredValue": v}]},
                            "format": {"backgroundColor": {"red": r, "green": g, "blue": b}}}}}})
    ws.spreadsheet.batch_update({"requests": reqs})
    print(f"已建立「{ws.title}」分頁：{len(header)} 欄、凍結表頭與前 4 欄、審核狀態下拉選單")


def cmd_push(month: str, overwrite: bool):
    src = csv_path(month)
    df = pd.read_csv(src, encoding="utf-8-sig", dtype=str).fillna("")
    m = open_master(month, "sheets")
    existing = set(m.load()[KEY]) if len(m.load()) else set()
    rows = []
    for r in df.to_dict("records"):
        if r[KEY] in existing and not overwrite:
            continue
        r.setdefault("月份", month_of(r[KEY]))
        r["版本"] = r.get("版本") or "1"
        r.update({"最後更新": now(), "最後更新者": "從 CSV 搬入"})
        rows.append(r)
    m.table.ensure_header()
    m.table.upsert(rows)
    skipped = len(df) - len(rows)
    print(f"已上傳 {len(rows)} 檔到活動主檔" + (f"；{skipped} 檔已存在略過（要覆蓋加 --overwrite）" if skipped else ""))


def cmd_pull(month: str):
    df = open_master(month, "sheets").load()
    if df.empty:
        raise SystemExit(f"試算表裡沒有 {month} 的活動")
    df.to_csv(csv_path(month), index=False, encoding="utf-8-sig")
    print(f"已存回離線 CSV：{csv_path(month).relative_to(ROOT)}（{len(df)} 檔）")


def cmd_status(month: str, source: str):
    m = open_master(month, source)
    df = m.load()
    print(f"=== {month} 活動主檔（{m.label}）===")
    for r in df.to_dict("records"):
        steps = [f"v{r.get('版本') or 1}", r.get("審核狀態") or "（無狀態）"]
        if r.get("優惠碼狀態"):
            steps.append(f"碼：{r['優惠碼'] or r['優惠碼狀態']}")
        if r.get("素材狀態"):
            steps.append(f"素材：{r['素材狀態']}")
        if r.get("碼使用次數"):
            steps.append(f"成效：使用 {r['碼使用次數']} 次、淨毛利 {r.get('碼淨毛利')}")
        print(f"{r[KEY]} {r.get('活動名稱', '')}｜" + "｜".join(steps))


def main():
    ap = argparse.ArgumentParser(description="活動主檔（Google Sheets／離線 CSV）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="檢查試算表連線")
    sub.add_parser("init", help="建立分頁與表頭")
    p = sub.add_parser("push", help="離線 CSV → 試算表")
    p.add_argument("--month", default="2026-12")
    p.add_argument("--overwrite", action="store_true", help="試算表已有的編號也覆蓋")
    p = sub.add_parser("pull", help="試算表 → 離線 CSV")
    p.add_argument("--month", default="2026-12")
    p = sub.add_parser("status", help="列出每檔活動進度")
    p.add_argument("--month", default="2026-12")
    add_source_arg(p)
    a = ap.parse_args()
    if a.cmd == "check":
        ws = open_worksheet()
        print(f"✓ 連線成功：{ws.spreadsheet.title} ／ {ws.title}（{len(SheetTable(ws).read())} 列）")
    elif a.cmd == "init":
        cmd_init()
    elif a.cmd == "push":
        cmd_push(a.month, a.overwrite)
    elif a.cmd == "pull":
        cmd_pull(a.month)
    else:
        cmd_status(a.month, a.source)


if __name__ == "__main__":
    main()
