"""活動毛利檢討：活動結束後，比較實際毛利與提案預估（加分項）。

用法：
    python src/margin_review.py                     # 預設 --today 2026-11-27（訂單匯出最後一天）
    python src/margin_review.py --today 2026-12-31

做法：
- 活動清單：outputs/2026年優惠規劃_更新.xlsx（含 12 月已核准提案）；沒有就用 data/2026年優惠規劃.xlsx
- 實際：只算「已完成」訂單（同 R19），訂單歸屬沿用 activity_rank.attribute_orders
  實際淨毛利 = 實付 − 商品成本（依下單日成本）− KOC 分潤
- 預估：
  - 有提案試算的（data/提案_*.csv 的「最慘毛利率」「組合N_毛利率」）→ 用提案當時的數字
  - 沒有提案試算的舊活動 → 用同一套最慘疊加試算（margin.worst_case）回算，標「系統回算」
- 比較：
  - 實際最低單筆毛利率 < 預估最慘 → 試算漏算了某種疊加，需檢查
  - 實際整體毛利率 vs 預估：差幾個百分點，給下次提案參考
- 組合價、贈品：訂單匯出沒有欄位能辨識，列出但不比較（同 activity_rank）
- 只列「已結束」與「進行中」的活動；進行中算到 --today，標明是期中數字

產出：
- outputs/活動毛利檢討_<today>.xlsx   工作表：檢討總表、說明
"""
from __future__ import annotations

import argparse

import pandas as pd

from activity_rank import AUTO_TYPES, CODE_TYPES, CREDIT_TYPES, UNTRACKABLE, attribute_orders
from common import DATA, OUT, find_file, load_config, load_orders, load_products, order_costs, parse_discount
from margin import auto_discounts, worst_case


def load_plan() -> pd.DataFrame:
    """優惠規劃表：優先用系統更新版（含 12 月核准提案）。"""
    try:
        path = find_file("2026年優惠規劃_更新*.xlsx", OUT)
    except FileNotFoundError:
        path = find_file("2026年優惠規劃*.xlsx", DATA)
    df = pd.read_excel(path, sheet_name=0).dropna(subset=["編號"])
    for c in ["開始日", "結束日"]:
        df[c] = pd.to_datetime(df[c])
    df["代碼／前綴"] = df["代碼／前綴"].fillna("").astype(str).str.strip()
    df["編號"] = df["編號"].astype(str).str.strip()
    return df[df["審核狀態"] == "審核通過"].reset_index(drop=True)


def load_proposal_forecasts() -> dict[str, dict]:
    """提案當時的預估：{提案編號: {最慘, 一般}}，毛利率為 0–1 的小數。"""
    out = {}
    for path in sorted(DATA.glob("提案_*.csv")):
        df = pd.read_csv(path, encoding="utf-8-sig", dtype=str)
        if "最慘毛利率" not in df.columns:
            continue
        for _, r in df.iterrows():
            worst = _rate(r.get("最慘毛利率"))
            if worst is None:
                continue
            combos = [_rate(r.get(f"組合{i}_毛利率")) for i in range(1, 4)]
            combos = [c for c in combos if c is not None]
            out[str(r["提案編號"]).strip()] = {
                "最慘": worst, "一般": sum(combos) / len(combos) if combos else None,
                "來源": f"提案試算（{path.name}）",
            }
    return out


def _rate(v) -> float | None:
    try:
        s = str(v).strip().rstrip("%")
        return float(s) / 100 if s and s.lower() != "nan" else None
    except ValueError:
        return None


def backcalc(p: pd.Series, plan: pd.DataFrame, products: pd.DataFrame, rules: dict) -> dict | None:
    """沒有提案試算的活動：用同一套最慘疊加試算回算（與 coupon_gen 相同參數）。"""
    rule = parse_discount(p["優惠內容"], p["優惠類型"])
    if rule is None:
        return None
    mr, cr = rules["margin"], rules["coupon"]
    others = plan[plan["編號"] != p["編號"]]
    autos, _ = auto_discounts(others, cr["auto_types"], p["開始日"], p["結束日"])
    stack = p["優惠類型"] in AUTO_TYPES or str(p.get("可否與自動折扣併用", "")).strip() == "可"
    commission = rules["koc"]["commission_rate"] if p["優惠類型"] == "KOC 碼" else 0.0
    w = worst_case(rule, autos, p["開始日"], p["結束日"], products, store_credit=mr["store_credit"],
                   max_qty=mr["max_qty"], commission_rate=commission, stack=stack)
    if w["毛利率"] is None:
        return None
    note = w["說明"] if p["優惠類型"] in CODE_TYPES else w["說明"].replace("本碼", "本活動")
    return {"最慘": w["毛利率"], "一般": None, "來源": "系統回算（當時無提案試算）", "最慘情境": note}


def main():
    ap = argparse.ArgumentParser(description="活動毛利檢討：實際 vs 提案預估")
    ap.add_argument("--today", default="2026-11-27", help="資料截止日（題目設定為 2026-11-27）")
    args = ap.parse_args()
    today = pd.Timestamp(args.today)
    rules = load_config("rules.toml")
    koc_rate = rules["koc"]["commission_rate"]
    tol = rules.get("margin_review", {}).get("tolerance", 0.005)

    plan = load_plan()
    products = load_products()
    orders = load_orders()
    data_start = orders["下單時間"].min().normalize()
    data_end = min(orders["下單時間"].max().normalize(), today)
    orders = orders[orders["下單時間"] < data_end + pd.Timedelta(days=1)]
    done = orders[orders["訂單狀態"] == "已完成"].copy()
    done["成本"] = order_costs(done, products).values
    done["日"] = done["下單時間"].dt.normalize()
    done["實付金額"] = pd.to_numeric(done["實付金額"], errors="coerce").fillna(0)

    # 只看訂單資料期間內有跑、且已開始的活動；全年常態（生日禮、LINE 好友禮）期間太長不適合當一檔活動檢討
    acts = plan[(plan["開始日"] <= data_end) & (plan["結束日"] >= data_start)
                & ((plan["結束日"] - plan["開始日"]).dt.days < 180)].copy()
    hits = attribute_orders(done, acts).merge(done[["訂單編號", "實付金額", "成本"]], on="訂單編號")
    forecasts = load_proposal_forecasts()

    rows = []
    for _, p in acts.sort_values("開始日").iterrows():
        ended = p["結束日"] <= data_end
        base = {"編號": p["編號"], "活動": p["優惠名稱"], "類型": p["優惠類型"],
                "期間": f"{p['開始日']:%m/%d}–{p['結束日']:%m/%d}",
                "狀態": "已結束" if ended else f"進行中（算到 {data_end:%m/%d}）"}
        if p["優惠類型"] in UNTRACKABLE or p["優惠類型"] in CREDIT_TYPES:
            why = "訂單匯出無法辨識是哪一檔" if p["優惠類型"] in UNTRACKABLE else "購物金每檔都會疊加，已算進最慘試算，不單獨檢討"
            rows.append({**base, "判讀": f"不比較：{why}"})
            continue

        g = hits[hits["編號"] == p["編號"]].copy()
        g["分潤"] = g["實付金額"] * koc_rate if p["優惠類型"] == "KOC 碼" else 0.0
        g["毛利"] = g["實付金額"] - g["成本"] - g["分潤"]
        g = g[g["實付金額"] > 0]
        rev = g["實付金額"].sum()
        actual = g["毛利"].sum() / rev if rev else None
        per = g["毛利"] / g["實付金額"]
        lowest = per.min() if len(g) else None

        f = forecasts.get(p["編號"]) or backcalc(p, plan, products, rules)
        worst = f["最慘"] if f else None
        below = int((per < worst - tol).sum()) if worst is not None and len(g) else 0

        if not len(g):
            verdict = "沒有已完成訂單可比較"
        elif worst is None:
            verdict = "無法試算預估（優惠內容無法解析）"
        elif below:
            verdict = (f"⚠ 有 {below} 筆訂單低於預估最慘 {worst:.1%}（最低 {lowest:.1%}）："
                       "試算漏算了某種疊加或成本，下次提案要補進去")
        elif f.get("一般") is not None:
            diff = actual - f["一般"]
            verdict = (f"沒有訂單跌破最慘；實際比提案一般預估{'高' if diff >= 0 else '低'} {abs(diff) * 100:.1f} 個百分點"
                       + ("，預估可再樂觀一點" if diff >= 0.05 else "，下次提案可下修預估" if diff <= -0.05 else "，預估準確"))
        else:
            verdict = f"沒有訂單跌破最慘；實際整體比最慘高 {(actual - worst) * 100:.1f} 個百分點（最慘只是下限）"

        rows.append({
            **base,
            "完成訂單": len(g), "業績（實付）": round(rev), "商品成本": round(g["成本"].sum()),
            "KOC 分潤": round(g["分潤"].sum()), "淨毛利": round(g["毛利"].sum()),
            "實際毛利率": actual, "實際最低單筆毛利率": lowest,
            "預估一般毛利率": f.get("一般") if f else None, "預估最慘毛利率": worst,
            "實際−預估最慘（百分點）": round((actual - worst) * 100, 1) if actual is not None and worst is not None else None,
            "低於最慘的訂單": below, "預估來源": f["來源"] if f else "—",
            "預估最慘情境": (f or {}).get("最慘情境", ""), "判讀": verdict,
        })

    df = pd.DataFrame(rows)
    show = df.copy()
    for c in ["實際毛利率", "實際最低單筆毛利率", "預估一般毛利率", "預估最慘毛利率"]:
        if c in show:
            show[c] = show[c].map(lambda v: f"{v:.1%}" if pd.notna(v) else "—")
    for c in ["完成訂單", "業績（實付）", "商品成本", "KOC 分潤", "淨毛利", "低於最慘的訂單"]:
        if c in show:
            show[c] = show[c].astype("Int64")
    show = show.astype(object).where(show.notna(), "—")
    show.insert(0, "資料截止", f"{data_end:%Y-%m-%d}")

    notes = pd.DataFrame({"說明": [
        f"訂單資料：{data_start:%Y-%m-%d}～{data_end:%Y-%m-%d}，只算已完成訂單（取消、退貨不算）。",
        "實際淨毛利 = 實付 − 商品成本（依下單日有效成本，含贈品）− KOC 分潤（實付 × 10%）。",
        "預估最慘：提案或系統試算的「最慘疊加」毛利率，是下限；實際平均本來就應高於它。",
        f"「低於最慘的訂單」：單筆毛利率比預估最慘還低 {tol * 100:.1f} 個百分點以上，代表試算漏算了某種情況。",
        "預估一般：提案三種購物組合的毛利率平均；舊活動沒有提案試算，只有系統回算的最慘值。",
        "一筆訂單同時用碼又有全館折扣，會同時算進兩檔活動。",
        "組合價、贈品：訂單匯出沒有欄位能辨識，不比較。全年常態活動（生日禮、LINE 好友禮）不列入。",
    ]})

    path = OUT / f"活動毛利檢討_{data_end:%Y-%m-%d}.xlsx"
    with pd.ExcelWriter(path) as w:
        show.to_excel(w, sheet_name="檢討總表", index=False)
        notes.to_excel(w, sheet_name="說明", index=False)

    print(f"=== 活動毛利檢討（資料到 {data_end:%Y-%m-%d}）===")
    for _, r in show.iterrows():
        print(f"  {r['編號']} {r['活動']}（{r['狀態']}）實際 {r.get('實際毛利率', '—')}｜預估最慘 "
              f"{r.get('預估最慘毛利率', '—')}｜{r['判讀']}")
    print(f"\n已輸出：{path}")


if __name__ == "__main__":
    main()
