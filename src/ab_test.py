"""素材 A/B 比較：同一個廣告活動底下的素材，比誰的每筆購買成本（CPA）低（加分項）。

用法：
    python src/ab_test.py                       # 預設 --today 2026-11-27
    python src/ab_test.py --today 2026-12-07 --days 14

做法：
- 一組 = 同平台、同廣告活動（campaign）底下 2 支以上的導購素材；加好友廣告不比（R35）
- 只比「大家都有在跑」的同一段日子（避免拿不同檔期比），往回看 --days 天，最晚到 --today
- 勝出看 CPA（花費 ÷ 購買數）；ROAS、點擊率一併列出
- 是不是真的贏：以花費當曝光量做二項檢定（兩支 CPA 一樣時，購買數照花費比例分配的機率），
  p < 0.05 才標「勝出」，否則標「再觀察」
- 樣本太少（同時期天數或點擊數不足）標「樣本不足」，門檻在 config/rules.toml 的 [ab_test]

產出：
- outputs/素材AB比較_<today>.xlsx   工作表：比較結果、素材明細、說明
"""
from __future__ import annotations

import argparse
from math import comb

import pandas as pd

from ads import load_ads
from common import OUT, fmt_money, load_config


def binom_two_sided(k: int, n: int, p: float) -> float:
    """精確二項檢定（雙尾）：機率不大於觀察值的結果加總。"""
    if n == 0:
        return 1.0
    probs = [comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(n + 1)]
    obs = probs[k]
    return min(1.0, sum(q for q in probs if q <= obs * (1 + 1e-9)))


def compare(group: pd.DataFrame, cfg: dict) -> tuple[dict, pd.DataFrame]:
    """group：同一組素材的每日資料（已限定在比較期間）。回傳（結果列, 素材明細）。"""
    active = group[group["spend"] > 0]
    days_per_ad = active.groupby("ad")["date"].apply(set)
    common = set.intersection(*days_per_ad) if len(days_per_ad) else set()
    g = active[active["date"].isin(common)]
    s = g.groupby("ad").agg(spend=("spend", "sum"), impressions=("impressions", "sum"), clicks=("clicks", "sum"),
                            purchases=("purchases", "sum"), revenue=("revenue", "sum")).reset_index()
    s["cpa"] = s["spend"] / s["purchases"].where(s["purchases"] > 0)
    s["roas"] = s["revenue"] / s["spend"]
    s["ctr"] = s["clicks"] / s["impressions"]
    s = s.sort_values(["cpa", "roas"], ascending=[True, False], na_position="last").reset_index(drop=True)

    row = {"比較期間": f"{min(common):%m/%d}–{max(common):%m/%d}" if common else "—",
           "同時期天數": len(common), "素材數": len(days_per_ad)}
    if len(common) < cfg["min_overlap_days"]:
        return {**row, "結果": "樣本不足", "說明": f"同時在跑只有 {len(common)} 天（需 ≥ {cfg['min_overlap_days']} 天）"}, s
    low = s[s["clicks"] < cfg["min_clicks"]]
    if len(low):
        return {**row, "結果": "樣本不足",
                "說明": "、".join(low["ad"]) + f" 點擊數不到 {cfg['min_clicks']}"}, s

    a, b = s.iloc[0], s.iloc[1]
    row.update({"勝出素材": a["ad"], "勝出 CPA": a["cpa"], "勝出 ROAS": a["roas"],
                "對手素材": b["ad"], "對手 CPA": b["cpa"], "對手 ROAS": b["roas"]})
    if pd.isna(a["cpa"]):
        return {**row, "勝出素材": "—", "結果": "都沒有購買", "說明": "同時期內每支素材都 0 購買"}, s

    n = int(a["purchases"] + b["purchases"])
    p = binom_two_sided(int(a["purchases"]), n, a["spend"] / (a["spend"] + b["spend"]))
    gap = (b["cpa"] / a["cpa"] - 1) if pd.notna(b["cpa"]) else None
    row["p 值"] = round(p, 4)
    row["CPA 差距"] = f"對手貴 {gap:.0%}" if gap is not None else "對手 0 購買"
    if p < cfg["alpha"]:
        row["結果"] = "勝出"
        row["說明"] = (f"{a['ad']} 每筆購買 {fmt_money(a['cpa'])}，比 {b['ad']} 省"
                     + (f" {fmt_money(b['cpa'] - a['cpa'])}" if gap is not None else "（對手 0 購買）")
                     + "；勝出素材可作為下月提案與新素材測試參考，預算調整以週報建議為準")
    else:
        row["結果"] = "再觀察"
        row["說明"] = f"目前 {a['ad']} 較好，但差距可能是運氣（p = {p:.2f}），先不下結論"
    return row, s


def main():
    ap = argparse.ArgumentParser(description="素材 A/B 比較")
    ap.add_argument("--today", default="2026-11-27", help="資料截止日（題目設定為 2026-11-27）")
    ap.add_argument("--days", type=int, default=None, help="往回看幾天（預設看 rules.toml）")
    args = ap.parse_args()
    rules = load_config("rules.toml")
    cfg = {"min_overlap_days": 3, "min_clicks": 300, "alpha": 0.05, "lookback_days": 14,
           **rules.get("ab_test", {})}
    days = args.days or cfg["lookback_days"]
    today = pd.Timestamp(args.today)
    start = today - pd.Timedelta(days=days - 1)

    ads = load_ads()
    friend = ads["ad"].astype(str).str.contains("|".join(rules["weekly"]["friend_ad_keywords"]))
    ads = ads[~friend & (ads["date"] >= start) & (ads["date"] <= today)]

    results, details = [], []
    for (platform, campaign), g in ads.groupby(["platform", "campaign"]):
        if g.loc[g["spend"] > 0, "ad"].nunique() < 2:
            continue
        row, s = compare(g, cfg)
        results.append({"平台": platform, "廣告活動": campaign, **row})
        s.insert(0, "廣告活動", campaign)
        s.insert(0, "平台", platform)
        s.insert(2, "排名", range(1, len(s) + 1))
        details.append(s)

    order = {"勝出": 0, "再觀察": 1, "都沒有購買": 2, "樣本不足": 3}
    res = pd.DataFrame(results)
    if len(res):
        res = res.sort_values("結果", key=lambda c: c.map(order)).reset_index(drop=True)
    for c in ["勝出 CPA", "對手 CPA"]:
        if c in res:
            res[c] = res[c].map(lambda v: round(v) if pd.notna(v) else "—")
    for c in ["勝出 ROAS", "對手 ROAS"]:
        if c in res:
            res[c] = res[c].map(lambda v: round(v, 2) if pd.notna(v) else "—")
    res = res.astype(object).where(res.notna(), "—")
    res.insert(0, "資料期間", f"{start:%Y-%m-%d}～{today:%Y-%m-%d}")

    det = pd.concat(details, ignore_index=True) if details else pd.DataFrame()
    if len(det):
        det["spend"] = det["spend"].round()
        det["cpa"] = det["cpa"].round()
        det["roas"] = det["roas"].round(2)
        det["ctr"] = det["ctr"].map(lambda v: f"{v:.2%}")
        det = det.rename(columns={"ad": "素材", "spend": "花費（未稅）", "impressions": "曝光", "clicks": "點擊",
                                  "purchases": "購買數", "revenue": "購買金額", "cpa": "CPA", "roas": "ROAS",
                                  "ctr": "點擊率"})

    notes = pd.DataFrame({"說明": [
        f"資料期間：{start:%Y-%m-%d}～{today:%Y-%m-%d}（往回 {days} 天，整段投放期間，跟投廣週報的週期分開算；"
        "只看一週樣本多半不夠）。",
        "本表只當素材參考（下月提案、新素材測試）；預算調整以投廣週報的加碼／維持／暫停建議為準（R32）。",
        "一組 = 同平台、同廣告活動底下 2 支以上的導購素材；加好友廣告看好友數，不比 CPA（R35）。",
        "只比每支素材都有花費的同一批日子，避免拿不同檔期、不同星期幾來比。",
        "勝出看 CPA（花費 ÷ 購買數），越低越好；ROAS、點擊率當參考。",
        f"「勝出」= 二項檢定 p < {cfg['alpha']}：兩支 CPA 若其實一樣，購買數會照花費比例分，"
        "p 值是「純靠運氣也會分得這麼懸殊」的機率。",
        f"「樣本不足」= 同時期少於 {cfg['min_overlap_days']} 天，或有素材點擊數不到 {cfg['min_clicks']}。",
        "門檻可在 config/rules.toml 的 [ab_test] 調整。",
    ]})

    path = OUT / f"素材AB比較_{today:%Y-%m-%d}.xlsx"
    with pd.ExcelWriter(path) as w:
        res.to_excel(w, sheet_name="比較結果", index=False)
        det.to_excel(w, sheet_name="素材明細", index=False)
        notes.to_excel(w, sheet_name="說明", index=False)

    print(f"=== 素材 A/B 比較 {start:%m/%d}–{today:%m/%d} ===")
    for _, r in res.iterrows():
        print(f"  [{r['結果']}] {r['平台']}｜{r['廣告活動']}（{r['比較期間']}）：{r['說明']}")
    print(f"\n已輸出：{path}")


if __name__ == "__main__":
    main()
