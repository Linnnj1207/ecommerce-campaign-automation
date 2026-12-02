"""優惠碼使用成效（R18、R19）。

用法：
    python src/coupon_report.py --month 2026-10

產出：outputs/優惠碼成效_2026-10.xlsx
    - 成效：每個碼的使用次數、業績、折扣、成本、毛利、KOC 分潤、淨毛利
    - 異常：超過每會員限用次數、在活動期間外使用、規劃表查無此碼、不可併用卻被併用
"""
from __future__ import annotations

import argparse
import re

import pandas as pd

from master import add_source_arg, open_master
from common import OUT, fmt_money, load_config, load_orders, load_products, load_promotions, order_costs


def per_member_limit(v) -> int | None:
    """「1」「1（限壽星當月）」→ 1；「不限」或空白 → None。"""
    m = re.match(r"\s*(\d+)", str(v))
    return int(m[1]) if m else None


def build(month: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    rules = load_config("rules.toml")
    rate = rules["koc"]["commission_rate"]
    start = pd.Timestamp(f"{month}-01")
    end = start + pd.offsets.MonthEnd(0) + pd.Timedelta(hours=23, minutes=59, seconds=59)

    orders = load_orders()
    products = load_products()
    promos = load_promotions()
    orders["商品成本"] = order_costs(orders, products)

    m = orders[(orders["下單時間"] >= start) & (orders["下單時間"] <= end)]
    used = m[m["優惠代碼"] != ""]

    # 當月有效的碼（就算沒人用也要列出來，例如碼沒貼進後台）
    code_promos = promos[promos["需優惠碼"] == "是"]
    active = code_promos[(code_promos["開始日"] <= end) & (code_promos["結束日"] >= start)]
    codes = sorted(set(active["代碼／前綴"]) | set(used["優惠代碼"]))
    plan = code_promos.drop_duplicates("代碼／前綴", keep="last").set_index("代碼／前綴")

    rows, issues = [], []
    for code in codes:
        g = used[used["優惠代碼"] == code]
        done = g[g["訂單狀態"] == "已完成"]
        info = plan.loc[code] if code in plan.index else None
        is_koc = info is not None and info["優惠類型"] == "KOC 碼"
        revenue = done["實付金額"].sum()
        cost = done["商品成本"].sum()
        commission = round(revenue * rate) if is_koc else 0
        gross = revenue - cost
        rows.append({
            "優惠碼": code,
            "活動": info["優惠名稱"] if info is not None else "（規劃表查無）",
            "類型": info["優惠類型"] if info is not None else "",
            "使用次數": len(g),
            "完成訂單": len(done),
            "取消": int((g["訂單狀態"] == "已取消").sum()),
            "退貨": int((g["訂單狀態"] == "已退貨").sum()),
            "業績（完成實付）": revenue,
            "商品原價": done["商品原價小計"].sum(),
            "碼折抵": done["優惠代碼折抵"].sum(),
            "同時疊加自動折扣": done["全館活動折抵"].sum(),
            "購物金折抵": done["購物金折抵"].sum(),
            "商品成本": cost,
            "毛利（實付−成本）": gross,
            "KOC 分潤": commission,
            "淨毛利": gross - commission,
            "淨毛利率": round((gross - commission) / revenue, 3) if revenue else None,
        })

        # ---- 異常檢查 ----
        if info is None:
            issues.append({"優惠碼": code, "類型": "規劃表查無此碼", "說明": f"{len(g)} 筆訂單使用，但規劃表沒有登記"})
            continue
        if len(g) == 0:
            issues.append({"優惠碼": code, "類型": "當月零使用",
                           "說明": "活動期間內沒有任何訂單使用，請確認碼是否已貼進官網後台"})
        limit = per_member_limit(info["每會員限用次數"])
        if limit:
            over = g.groupby("會員編號").size()
            over = over[over > limit]
            for member, n in over.items():
                ids = "、".join(g[g["會員編號"] == member]["訂單編號"])
                issues.append({"優惠碼": code, "類型": "超過每會員限用次數",
                               "說明": f"會員 {member} 使用 {n} 次（上限 {limit}）：{ids}"})
        outside = g[(g["下單時間"] < info["開始日"]) |
                    (g["下單時間"] > info["結束日"] + pd.Timedelta(hours=23, minutes=59, seconds=59))]
        if len(outside):
            issues.append({"優惠碼": code, "類型": "活動期間外使用",
                           "說明": f"{len(outside)} 筆：" + "、".join(outside["訂單編號"])})
        if str(info["可否與自動折扣併用"]).strip() == "不可":
            stacked = g[g["全館活動折抵"] > 0]
            if len(stacked):
                issues.append({"優惠碼": code, "類型": "設定不可併用卻被併用",
                               "說明": f"{len(stacked)} 筆：" + "、".join(stacked["訂單編號"])})

    return pd.DataFrame(rows), pd.DataFrame(issues, columns=["優惠碼", "類型", "說明"])


def main():
    ap = argparse.ArgumentParser(description="優惠碼使用成效")
    ap.add_argument("--month", default="2026-10", help="報表月份，例如 2026-10")
    add_source_arg(ap)
    args = ap.parse_args()

    report, issues = build(args.month)
    path = OUT / f"優惠碼成效_{args.month}.xlsx"
    note = pd.DataFrame({"說明": [
        f"資料：官網訂單匯出、商品成本表、2026年優惠規劃；月份 {args.month}",
        "業績、成本、毛利只計「已完成」訂單；取消與退貨列出筆數但不計入（R19）",
        "成本依下單日當時有效的成本（例：玻尿酸精華 9/1 起 $330）",
        "KOC 分潤 = 完成訂單實付 × 10%（R19）；淨毛利 = 毛利 − 分潤",
        "購物金、全館自動折扣若與碼同時使用，已反映在實付與毛利中",
    ]})
    with pd.ExcelWriter(path) as w:
        report.to_excel(w, sheet_name="成效", index=False)
        issues.to_excel(w, sheet_name="異常", index=False)
        note.to_excel(w, sheet_name="說明", index=False)

    print(f"\n=== {args.month} 優惠碼成效 ===")
    for r in report.to_dict("records"):
        print(f"{r['優惠碼']:<12} 使用 {r['使用次數']:>3} 次｜完成 {r['完成訂單']:>3}"
              f"｜業績 {fmt_money(r['業績（完成實付）']):>9}｜分潤 {fmt_money(r['KOC 分潤']):>7}"
              f"｜淨毛利 {fmt_money(r['淨毛利']):>9}")
    print(f"\n異常 {len(issues)} 筆" + ("：" if len(issues) else ""))
    for r in issues.itertuples():
        print(f"  - [{r.類型}] {r.優惠碼}：{r.說明[:80]}")
    print(f"\n已輸出：{path}")
    write_back(report, args.month, args.source)


def write_back(report: pd.DataFrame, month: str, source: str):
    """⓪ 把每個碼的成效寫回活動主檔中使用這個碼的活動（主檔裡沒有的碼略過，例如年初的舊碼）。"""
    master = open_master(month, source)
    if master.mode != "sheets" or report.empty:
        return
    rows = master._all().fillna("")
    if "優惠碼" not in rows.columns:
        return
    pid_of = {c: pid for pid, c in zip(rows["提案編號"], rows["優惠碼"]) if c}
    changes = {pid_of[r["優惠碼"]]: {"碼使用次數": int(r["使用次數"]), "碼業績": round(r["業績（完成實付）"]),
                                    "碼淨毛利": round(r["淨毛利"]), "成效月份": month}
               for r in report.to_dict("records") if r["優惠碼"] in pid_of}
    if not changes:
        print(f"活動主檔裡沒有 {month} 用到的碼，成效不回寫")
    master.update(changes)


if __name__ == "__main__":
    main()
