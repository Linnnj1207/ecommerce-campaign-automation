"""共用工具：讀檔、拆商品明細、依生效日取成本、解析優惠內容。"""
from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path

import pandas as pd

# Windows 終端機顯示中文
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
CONF = ROOT / "config"
OUT = ROOT / "outputs"
OUT.mkdir(exist_ok=True)


def is_approval_reference(proposal: str, version: str) -> bool:
    """Validate the campaign and version used in December output filenames."""
    return bool(re.fullmatch(r"D2612[0-9]{2}", proposal) and re.fullmatch(r"v[1-9][0-9]*", version))


def load_config(name: str) -> dict:
    with open(CONF / name, "rb") as f:
        return tomllib.load(f)


def find_file(pattern: str, folder: Path = DATA) -> Path:
    files = sorted(folder.glob(pattern))
    if not files:
        raise FileNotFoundError(f"找不到資料檔：{folder.relative_to(ROOT)}/{pattern}")
    return files[-1]  # 有多個版本時取檔名排序最後一個（通常是最新日期）


# ---------- 商品與成本 ----------

def load_products() -> pd.DataFrame:
    """商品成本表。同一品號可能有多筆（成本調整），保留全部。"""
    df = pd.read_excel(find_file("商品成本表*.xlsx"))
    df["成本生效日"] = pd.to_datetime(df["成本生效日"])
    return df


def cost_table_on(products: pd.DataFrame, date) -> pd.DataFrame:
    """回傳某一天有效的商品主檔（每個品號一筆，成本取生效日 ≤ date 的最新一筆）。"""
    date = pd.Timestamp(date)
    p = products[products["成本生效日"] <= date].sort_values("成本生效日")
    return p.groupby("品號").tail(1).set_index("品號")


# ---------- 訂單 ----------

ITEM_RE = re.compile(r"([A-Z]\d+)×(\d+)")


def load_orders() -> pd.DataFrame:
    df = pd.read_csv(find_file("官網訂單匯出_*.csv"), encoding="utf-8-sig")
    df["下單時間"] = pd.to_datetime(df["下單時間"])
    df["優惠代碼"] = df["優惠代碼"].fillna("").astype(str).str.strip()
    return df


def order_lines(orders: pd.DataFrame, products: pd.DataFrame) -> pd.DataFrame:
    """把「P03×1；C12×1」拆成一列一個品項，並依下單日帶入當時有效的成本。"""
    rows = []
    for oid, t, detail in zip(orders["訂單編號"], orders["下單時間"], orders["商品明細"]):
        for sku, qty in ITEM_RE.findall(str(detail)):
            rows.append((oid, t, sku, int(qty)))
    lines = pd.DataFrame(rows, columns=["訂單編號", "下單時間", "品號", "數量"]).sort_values("下單時間")
    costs = products[["品號", "成本生效日", "成本"]].sort_values("成本生效日")
    lines = pd.merge_asof(lines, costs, left_on="下單時間", right_on="成本生效日",
                          by="品號", direction="backward")
    missing = lines["成本"].isna()
    if missing.any():  # 下單日早於成本生效日：退而取最早一筆成本，並提示
        first = products.sort_values("成本生效日").groupby("品號")["成本"].first()
        lines.loc[missing, "成本"] = lines.loc[missing, "品號"].map(first)
        print(f"提醒：{missing.sum()} 個品項下單日早於成本生效日，已用最早成本代替。")
    lines["成本小計"] = lines["成本"] * lines["數量"]
    return lines


def order_costs(orders: pd.DataFrame, products: pd.DataFrame) -> pd.Series:
    """每筆訂單的商品成本合計（含贈品成本）。"""
    lines = order_lines(orders, products)
    return orders["訂單編號"].map(lines.groupby("訂單編號")["成本小計"].sum()).fillna(0)


# ---------- 優惠規劃表 ----------

def load_promotions() -> pd.DataFrame:
    df = pd.read_excel(find_file("2026年優惠規劃*.xlsx"), sheet_name=0)
    df = df.dropna(subset=["編號"])
    for c in ["開始日", "結束日"]:
        df[c] = pd.to_datetime(df[c])
    df["代碼／前綴"] = df["代碼／前綴"].fillna("").astype(str).str.strip()
    return df


def parse_rate(n: str) -> float:
    """「9 折」→0.9、「95 折」→0.95、「7 折」→0.7。"""
    n = int(n)
    return n / 10 if n < 10 else n / 100


def parse_discount(text: str, promo_type: str = "") -> dict | None:
    """把優惠內容文字解析成可計算的規則。解析不到回傳 None（不納入疊加試算，並提示）。

    回傳欄位：kind(percent/amount)、value、min_qty、threshold、scope(全館/課程/保養品)
    """
    t = str(text).replace(",", "")
    scope = "課程" if ("課程類" in t or promo_type == "課程折扣") else "全館"
    if m := re.search(r"任\s*(\d+)\s*件\s*(\d+)\s*折", t):
        return dict(kind="percent", value=parse_rate(m[2]), min_qty=int(m[1]), threshold=0, scope=scope)
    if m := re.search(r"任\s*(\d+)\s*件折\s*\$(\d+)", t):
        return dict(kind="amount", value=int(m[2]), min_qty=int(m[1]), threshold=0, scope=scope)
    if m := re.search(r"滿\s*\$(\d+)\s*折\s*\$(\d+)", t):
        return dict(kind="amount", value=int(m[2]), min_qty=1, threshold=int(m[1]), scope=scope)
    if m := re.search(r"(\d+)\s*折", t):
        return dict(kind="percent", value=parse_rate(m[1]), min_qty=1, threshold=0, scope=scope)
    return None


def fmt_money(x) -> str:
    return f"${x:,.0f}"
