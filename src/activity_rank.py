"""活動類型排行（R38）：月底整理「哪種活動真的有賺」，給下個月提案參考。

用法：
    python src/activity_rank.py                          # 預設 2026-10-01～2026-11-27（訂單匯出全期間）
    python src/activity_rank.py --start 2026-11-01 --end 2026-11-30

怎麼把訂單歸到活動（只算「已完成」訂單，取消、退貨不算，同 R19）：
- 優惠碼活動（活動碼、KOC 碼、生日碼）：訂單的「優惠代碼」對到規劃表的「代碼／前綴」
- 自動折扣活動（全館折扣、課程折扣、滿額折）：「全館活動折抵」> 0，且下單日在活動期間
- 購物金活動：「購物金折抵」> 0，且下單日在活動期間
- 組合價、贈品：官網訂單匯出沒有欄位能辨識（商品直接改價／系統照規則給），無法歸屬，列出但不計
- 一筆訂單可能同時用碼又有自動折扣（R07 疊加），會同時算進兩種類型，所以各類型加總不等於全部訂單

產出：
- outputs/活動類型排行_<開始>_<結束>.csv   每種活動類型：活動數、訂單、業績、折抵、成本、KOC 分潤、淨毛利、淨毛利率
- outputs/活動排行_<開始>_<結束>.csv       每個活動的同樣數字（下月提案可看到是哪一檔）
"""
from __future__ import annotations

import argparse

import pandas as pd

from common import OUT, fmt_money, load_orders, load_products, load_promotions, order_costs

CODE_TYPES = ["活動碼", "KOC 碼", "生日碼"]
AUTO_TYPES = ["全館折扣", "課程折扣", "滿額折"]
CREDIT_TYPES = ["購物金"]
UNTRACKABLE = ["組合價", "贈品"]
KOC_SHARE = 0.10  # R19


def attribute_orders(done: pd.DataFrame, promos: pd.DataFrame) -> pd.DataFrame:
    """每筆已完成訂單歸到哪些活動，回傳（訂單編號, 編號）。done 需有「日」欄（下單日）。"""
    hits = []
    code_map = {r["代碼／前綴"]: r["編號"] for _, r in promos.iterrows() if r["代碼／前綴"]}
    for _, o in done.iterrows():
        code = str(o["優惠代碼"] or "").strip()
        if code and code != "nan" and code in code_map:
            hits.append((o["訂單編號"], code_map[code]))
        for kind, col in ((AUTO_TYPES, "全館活動折抵"), (CREDIT_TYPES, "購物金折抵")):
            if float(o[col] or 0) > 0:
                act = promos[promos["優惠類型"].isin(kind) & (promos["開始日"] <= o["日"]) & (promos["結束日"] >= o["日"])]
                for pid in act["編號"]:
                    hits.append((o["訂單編號"], pid))
    return pd.DataFrame(hits, columns=["訂單編號", "編號"]).drop_duplicates()


def main():
    ap = argparse.ArgumentParser(description="活動類型排行（R38）")
    ap.add_argument("--start", default="2026-10-01")
    ap.add_argument("--end", default="2026-11-27")
    args = ap.parse_args()
    start, end = pd.Timestamp(args.start), pd.Timestamp(args.end) + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)

    promos = load_promotions()
    promos = promos[promos["審核狀態"] == "審核通過"]
    orders = load_orders()
    orders = orders[(orders["下單時間"] >= start) & (orders["下單時間"] <= end)].copy()
    done = orders[orders["訂單狀態"] == "已完成"].copy()
    done["成本"] = order_costs(done, load_products()).values
    done["日"] = done["下單時間"].dt.normalize()
    num = lambda c: pd.to_numeric(done[c], errors="coerce").fillna(0)
    done["折抵"] = num("全館活動折抵") + num("優惠代碼折抵") + num("購物金折抵")

    # 每筆訂單歸到哪些活動
    h = attribute_orders(done, promos)
    h = h.merge(done[["訂單編號", "實付金額", "折抵", "成本"]], on="訂單編號").merge(
        promos[["編號", "優惠名稱", "優惠類型", "開始日", "結束日"]], on="編號")
    h["實付金額"] = pd.to_numeric(h["實付金額"], errors="coerce").fillna(0)
    h["KOC 分潤"] = (h["實付金額"] * KOC_SHARE).where(h["優惠類型"] == "KOC 碼", 0)

    def summarize(g):
        rev, cost, share = g["實付金額"].sum(), g["成本"].sum(), g["KOC 分潤"].sum()
        net = rev - cost - share
        return pd.Series({
            "完成訂單": g["訂單編號"].nunique(), "業績（實付）": round(rev), "折抵合計": round(g["折抵"].sum()),
            "商品成本": round(cost), "KOC 分潤": round(share), "淨毛利": round(net),
            "淨毛利率": f"{net / rev:.1%}" if rev else "—", "平均客單": round(rev / g["訂單編號"].nunique()) if len(g) else 0,
        })

    by_act = h.groupby(["優惠類型", "編號", "優惠名稱"]).apply(summarize, include_groups=False).reset_index()
    by_type = h.groupby("優惠類型").apply(summarize, include_groups=False).reset_index()
    by_type.insert(1, "活動數", by_type["優惠類型"].map(h.groupby("優惠類型")["編號"].nunique()))

    # 基準：完全沒用任何優惠的訂單
    base = done[(done["折抵"] == 0) & (~done["訂單編號"].isin(h["訂單編號"]))].copy()
    base["實付金額"] = pd.to_numeric(base["實付金額"], errors="coerce").fillna(0)
    base["KOC 分潤"] = 0
    if len(base):
        b = summarize(base)
        by_type = pd.concat([by_type, pd.DataFrame([{"優惠類型": "（對照）無優惠", "活動數": 0, **b.to_dict()}])], ignore_index=True)

    # 期間內有、但訂單匯出無法歸屬的活動類型
    active = promos[(promos["開始日"] <= end) & (promos["結束日"] >= start)]
    for t in UNTRACKABLE:
        n = int((active["優惠類型"] == t).sum())
        if n:
            by_type = pd.concat([by_type, pd.DataFrame([{"優惠類型": t, "活動數": n, "完成訂單": "—", "業績（實付）": "—",
                                 "折抵合計": "—", "商品成本": "—", "KOC 分潤": "—", "淨毛利": "—",
                                 "淨毛利率": "訂單匯出無法辨識", "平均客單": "—"}])], ignore_index=True)

    rate = lambda s: pd.to_numeric(s.astype(str).str.rstrip("%"), errors="coerce")
    is_base = by_type["優惠類型"].str.startswith("（對照）")
    tracked = by_type[rate(by_type["淨毛利率"]).notna() & ~is_base].copy()
    tracked = tracked.iloc[rate(tracked["淨毛利率"]).sort_values(ascending=False).index.map(tracked.index.get_loc)]
    by_type = pd.concat([tracked, by_type[is_base], by_type[rate(by_type["淨毛利率"]).isna() & ~is_base]], ignore_index=True)
    by_type.insert(0, "排名", [str(i + 1) if i < len(tracked) else "—" for i in range(len(by_type))])
    period = f"{args.start}～{args.end}"
    by_type["期間"] = period
    by_act = by_act.sort_values("淨毛利", ascending=False)
    by_act["期間"] = period

    tag = f"{args.start}_{args.end}"
    p1, p2 = OUT / f"活動類型排行_{tag}.csv", OUT / f"活動排行_{tag}.csv"
    by_type.to_csv(p1, index=False, encoding="utf-8-sig")
    by_act.to_csv(p2, index=False, encoding="utf-8-sig")

    print(f"=== 活動類型排行 {period}（只算已完成訂單；一筆訂單疊加多種優惠會同時計入）===")
    for _, r in by_type.iterrows():
        rev = r["業績（實付）"]
        print(f"  {r['排名']:>2} {r['優惠類型']:<10} 活動 {r['活動數']} 檔｜訂單 {r['完成訂單']}｜業績 "
              f"{fmt_money(rev) if isinstance(rev, (int, float)) else rev}｜淨毛利率 {r['淨毛利率']}")
    print(f"\n已輸出：{p1}\n        {p2}")


if __name__ == "__main__":
    main()
