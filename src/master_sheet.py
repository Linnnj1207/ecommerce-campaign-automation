"""讀 Google 試算表「活動主檔」的審核欄位（唯讀）。

主管在 LINE 核准後，n8n「lumi 06」只回寫活動主檔（審核狀態、送審版本、核准版本），
提案 CSV 不會跟著改。所以素材要以活動主檔為準，否則 v2 核准後還會照 v1 做（R05、R08）。

讀取方式（依序）：
1. --master 檔案（或 LUMI_MASTER_FILE）：從試算表「檔案 → 下載」的 xlsx 或 csv（離線、展示用）
2. LUMI_SHEET_ID ＋ GOOGLE_APPLICATION_CREDENTIALS（服務帳戶金鑰 JSON 的路徑）：
   直接讀 Google Sheets API（試算表要「共用」給服務帳戶的信箱，檢視者即可）
3. 只有 LUMI_SHEET_ID（不用金鑰）：試算表開「知道連結的使用者可檢視」後，直接下載活動主檔 CSV。
   另設 LUMI_SHEET_GID（活動主檔分頁網址 #gid= 後面的數字）最準；沒設就依分頁名稱下載。
以上寫在環境變數或專案根目錄 .env；LUMI_SHEET_ID 填 ID 或整個試算表網址都可以。金鑰檔放本機，不要 commit。
都沒有 → 回傳 None，由呼叫端決定要不要退回提案 CSV。
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from urllib.parse import quote

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
KEY = "活動編號"
FIELDS = ["審核狀態", "送審版本", "核准版本"]


def env(name: str, default: str = "") -> str:
    """環境變數優先，其次專案根目錄 .env（與 Gemini 金鑰同一份）。"""
    if os.environ.get(name):
        return os.environ[name]
    f = ROOT / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            k, _, v = line.partition("=")
            if k.strip() == name and v.strip():
                return v.strip().strip('"').strip("'")
    return default


TAB = env("LUMI_SHEET_TAB", "活動主檔")


def _table(rows: list[list]) -> pd.DataFrame:
    """找有「活動編號」的那列當表頭（主檔上方有說明列），回傳 活動編號＋審核欄位。"""
    rows = [[str(c).strip() for c in (r or [])] for r in rows]
    h = next((i for i, r in enumerate(rows[:20]) if KEY in r), None)
    if h is None:
        raise ValueError(f"{TAB} 前 20 列找不到「{KEY}」表頭")
    head = rows[h]
    missing = [c for c in [KEY, *FIELDS] if c not in head]
    if missing:
        raise ValueError(f"{TAB} 缺少欄位：{'、'.join(missing)}")
    idx = {c: head.index(c) for c in [KEY, *FIELDS]}
    out = [{c: (r[j] if j < len(r) else "") for c, j in idx.items()} for r in rows[h + 1:]]
    df = pd.DataFrame(out, columns=[KEY, *FIELDS])
    return df[df[KEY].ne("")].drop_duplicates(KEY, keep="first")


def _from_file(path: Path) -> pd.DataFrame:
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        raw = pd.read_excel(path, sheet_name=TAB, header=None, dtype=str)
    else:
        raw = pd.read_csv(path, header=None, dtype=str, encoding="utf-8-sig")
    return _table(raw.fillna("").values.tolist())


def _from_api(sheet_id: str, cred: str) -> pd.DataFrame:
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2 import service_account
    creds = service_account.Credentials.from_service_account_file(
        cred, scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"])
    url = (f"https://sheets.googleapis.com/v4/spreadsheets/{sheet_id}/values/"
           f"{quote(TAB + '!A1:ZZ', safe='')}")
    res = AuthorizedSession(creds).get(url, params={"valueRenderOption": "FORMATTED_VALUE"}, timeout=20)
    if res.status_code != 200:
        raise RuntimeError(f"Google Sheets 回應 {res.status_code}：{res.text[:200]}")
    return _table(res.json().get("values", []))


def _from_public(sheet_id: str, gid: str) -> pd.DataFrame:
    """試算表開了「知道連結的使用者可檢視」時，不用金鑰直接下載 CSV。

    有 gid 用 export（照儲存格原樣）；沒有 gid 才用 gviz 依分頁名稱下載
    （gviz 會猜欄位型別，同一欄混文字和數字時可能漏值，建議設 LUMI_SHEET_GID）。
    """
    import io
    import urllib.error
    import urllib.request
    base = f"https://docs.google.com/spreadsheets/d/{quote(sheet_id, safe='')}"
    url = (f"{base}/export?format=csv&gid={quote(gid, safe='')}" if gid
           else f"{base}/gviz/tq?tqx=out:csv&headers=0&sheet={quote(TAB, safe='')}")
    req = urllib.request.Request(url, headers={"User-Agent": "lumi-automation"})
    try:
        with urllib.request.urlopen(req, timeout=20) as res:
            ctype, body = res.headers.get("Content-Type", ""), res.read()
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"下載活動主檔 CSV 失敗（HTTP {e.code}）：請確認試算表 ID、分頁 gid，"
                           "以及試算表已開「知道連結的使用者可檢視」") from None
    if "text/html" in ctype:  # 沒公開時 Google 會回登入頁，不是 CSV
        raise RuntimeError("下載到的是 Google 登入頁不是 CSV：試算表還沒開「知道連結的使用者可檢視」")
    raw = pd.read_csv(io.BytesIO(body), header=None, dtype=str, encoding="utf-8")
    try:
        return _table(raw.fillna("").values.tolist())
    except ValueError as e:
        raise ValueError(f"{e}（LUMI_SHEET_GID={gid} 可能不是「{TAB}」分頁：打開該分頁，"
                         "網址 #gid= 後面的數字才是）" if gid else str(e)) from None


def sheet_id_of(value: str) -> str:
    """LUMI_SHEET_ID 可以填 ID，也可以直接貼整個試算表網址。"""
    m = re.search(r"/spreadsheets/d/([A-Za-z0-9_-]+)", value)
    return m[1] if m else value.strip()


def read_master(file: str | None = None) -> tuple[pd.DataFrame, str] | None:
    """回傳（活動編號、審核狀態、送審版本、核准版本 的表, 來源說明）；沒設定時回傳 None。

    有設定卻讀不到會丟例外，不默默退回 CSV（避免用到舊版）。
    """
    file = file or env("LUMI_MASTER_FILE")
    if file:
        p = Path(file)
        p = p if p.is_absolute() else ROOT / p
        return _from_file(p), f"活動主檔匯出檔 {p.name}"
    sheet_id, cred = sheet_id_of(env("LUMI_SHEET_ID")), env("GOOGLE_APPLICATION_CREDENTIALS")
    if sheet_id and cred:
        cred = cred if Path(cred).is_absolute() else str(ROOT / cred)
        return _from_api(sheet_id, cred), "Google 試算表「活動主檔」（服務帳戶）"
    if sheet_id:
        return _from_public(sheet_id, env("LUMI_SHEET_GID")), "Google 試算表「活動主檔」（公開連結 CSV）"
    return None


def sync_master(props: pd.DataFrame, master_file: str | None = None, task: str = "做素材") -> pd.DataFrame:
    """R05、R08：審核狀態與核准版本以活動主檔為準，提案 CSV 只提供提案內容。

    主管在 LINE 核准、退回後，lumi 06 只改活動主檔，CSV 不會跟著改；不同步就會照舊狀態產碼、做素材。
    沒設定活動主檔時退回 CSV（離線展示），並提醒可能不是最新。
    task：訊息裡的用途（做素材、產碼）。
    """
    try:
        got = read_master(master_file)
    except Exception as e:  # 有設定卻讀不到：停下來，不默默用 CSV 的舊狀態
        raise SystemExit(f"讀不到活動主檔，為避免照舊的審核結果{task}，已停止：{e}\n"
                         "（確定要用提案 CSV 的話，暫時拿掉 LUMI_SHEET_ID／LUMI_MASTER_FILE 設定再跑）")
    if got is None:
        print("提醒：沒有設定活動主檔（LUMI_SHEET_ID 或 --master），審核狀態與核准版本改讀提案 CSV，"
              "LINE 審核的最新結果可能還沒反映")
        return props
    master, source = got
    m = master.set_index(KEY)
    props = props.copy()
    if "核准版本" not in props:
        props["核准版本"] = ""
    found = props["提案編號"].isin(m.index)
    for pid in props.loc[~found, "提案編號"]:
        print(f"提醒：{pid} 不在活動主檔，視為未核准（R08）")
    props.loc[~found, "審核狀態"] = "不在活動主檔"
    ids = props.loc[found, "提案編號"]
    for col in ("審核狀態", "核准版本"):
        old = props.loc[found, col].astype(str).str.strip()
        new = ids.map(m[col]).astype(str).str.strip()
        for pid, a, b in zip(ids, old, new):
            if a.lower() != b.lower():
                print(f"  {pid} {col}：提案 CSV「{a}」→ 活動主檔「{b}」")
        props.loc[found, col] = new.values
    print(f"審核狀態與核准版本已依{source}（{found.sum()} 檔）")
    return props
