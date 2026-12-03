"""毛利試算：算出「最慘疊加」情境下的毛利率（R06、R07、R16）。

情境設定（保守估計，寧可算得悲觀）：
- 每天找出當天同時有效的所有自動折扣（全館折扣、課程折扣、滿額折），假設全部一起套用
- 再加上這組碼（一筆訂單只能用一組碼，R07）
- 再扣掉 LINE 好友購物金（可與任何優惠疊加）
- KOC 碼再扣分潤
- 購物籃：每種商品各買 1～N 件，取毛利率最低的那一種
"""
from __future__ import annotations

import pandas as pd

from common import cost_table_on, parse_discount


def _apply(paid: float, subtotal: float, qty: int, category: str, d: dict) -> float:
    if d["scope"] == "課程" and category != "課程":
        return paid
    if d["scope"] == "保養品" and category != "保養品":
        return paid
    if qty < d["min_qty"] or subtotal < d["threshold"]:
        return paid
    return paid * d["value"] if d["kind"] == "percent" else paid - d["value"]


def worst_case(code_rule: dict, autos: list[dict], start, end, products: pd.DataFrame,
               store_credit: int = 100, max_qty: int = 4, commission_rate: float = 0.0,
               stack: bool = True) -> dict:
    """回傳最慘購物籃：毛利率、毛利、實付、說明。

    autos：[{名稱, 開始日, 結束日, rule}]，rule 為 parse_discount 的結果
    stack：True = 碼可與自動折扣併用；False = 只套碼
    """
    catalog = cost_table_on(products, start)
    catalog = catalog[catalog["售價"] > 0]
    worst = None
    for day in pd.date_range(start, end, freq="D"):
        today = [a for a in autos if a["開始日"] <= day <= a["結束日"]] if stack else []
        for sku, p in catalog.iterrows():
            for q in range(1, max_qty + 1):
                subtotal = p["售價"] * q
                if q < code_rule["min_qty"] or subtotal < code_rule["threshold"]:
                    continue  # 這個購物籃不能用這組碼
                paid = subtotal
                used = []
                for a in today:
                    new = _apply(paid, subtotal, q, p["類別"], a["rule"])
                    if new != paid:
                        used.append(a["名稱"])
                    paid = new
                paid = _apply(paid, subtotal, q, p["類別"], code_rule)
                paid = max(paid, 0)
                credit = min(store_credit, paid)
                paid -= credit
                commission = paid * commission_rate
                cost = p["成本"] * q
                profit = paid - cost - commission
                rate = profit / paid if paid > 0 else -1
                if worst is None or rate < worst["毛利率"]:
                    worst = {
                        "毛利率": rate, "毛利": round(profit), "實付": round(paid),
                        "說明": f"{day:%m/%d} 買 {q} 件{p['品名']}（原價 ${subtotal:,.0f}）"
                                + (f"，疊加 {'、'.join(used)}" if used else "")
                                + f"＋本碼＋購物金 ${credit:,.0f}"
                                + (f"，扣 KOC 分潤 ${commission:,.0f}" if commission else ""),
                    }
    return worst or {"毛利率": None, "毛利": None, "實付": None, "說明": "沒有購物籃符合使用門檻"}


def auto_discounts(promos: pd.DataFrame, auto_types: list[str], start, end,
                   extra: pd.DataFrame | None = None) -> tuple[list[dict], list[str]]:
    """找出與 [start, end] 重疊、且已審核通過的自動折扣。回傳（可計算的清單, 無法解析的名稱）。"""
    frames = [promos[["優惠名稱", "優惠類型", "開始日", "結束日", "優惠內容", "審核狀態"]]]
    if extra is not None and len(extra):
        frames.append(extra.rename(columns={"活動名稱": "優惠名稱"})[
            ["優惠名稱", "優惠類型", "開始日", "結束日", "優惠內容", "審核狀態"]])
    allp = pd.concat(frames, ignore_index=True)
    allp = allp[(allp["審核狀態"] == "審核通過") & (allp["優惠類型"].isin(auto_types))
                & (allp["開始日"] <= end) & (allp["結束日"] >= start)]
    autos, unparsed = [], []
    for r in allp.itertuples():
        rule = parse_discount(r.優惠內容, r.優惠類型)
        if rule is None:
            unparsed.append(r.優惠名稱)
        else:
            autos.append({"名稱": r.優惠名稱, "開始日": r.開始日, "結束日": r.結束日, "rule": rule})
    return autos, unparsed
