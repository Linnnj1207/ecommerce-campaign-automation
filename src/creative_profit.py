"""素材淨貢獻：整段廣告期間，每支素材估算賺多少（月底回饋，加分項）。

逐字稿 10:34、11:14：行銷想知道哪種素材真的有賺，下個月提案直接參考。
投廣週報只看一週（R26），這裡改用五個平台每日匯出的整段資料（逐字稿 12:10：10/26 到 11/27）。

用法：
    python src/creative_profit.py                  # 預設 --today 2026-11-27，從資料第一天算起
    python src/creative_profit.py --today 2026-12-31 --start 2026-12-01

做法：
- 估算淨貢獻 = 購買金額 × 平均商品毛利率 − 廣告花費
  平均商品毛利率是估算值（AI 建議），在 config/rules.toml 的 [creative_profit]，跟試算表「儀表板設定」一致
- 購買數、購買金額是各平台後台自行回報（R29）
- 加好友廣告看好友數，不列入（R35）
- 「需觀察」的新素材不在這裡判斷，網頁用投廣週報的標籤標出來、不列排名（R31）

產出：
- outputs/素材淨貢獻_<today>.xlsx   工作表：素材排行、說明
"""
from __future__ import annotations

import argparse

import pandas as pd

from ads import load_ads
from common import OUT, fmt_money, load_config


def main():
    ap = argparse.ArgumentParser(description="素材淨貢獻（整段廣告期間）")
    ap.add_argument("--today", default="2026-11-27", help="資料截止日（題目設定為 2026-11-27）")
    ap.add_argument("--start", default=None, help="起算日（預設＝廣告資料第一天）")
    args = ap.parse_args()
    rules = load_config("rules.toml")
    margin = float(rules.get("creative_profit", {}).get("avg_margin", 0.55))
    today = pd.Timestamp(args.today)

    ads = load_ads()
    friend = ads["ad"].astype(str).str.contains("|".join(rules["weekly"]["friend_ad_keywords"]))
    start = pd.Timestamp(args.start) if args.start else ads["date"].min()
    ads = ads[~friend & (ads["date"] >= start) & (ads["date"] <= today)]
    on = ads[ads["spend"] > 0]

    g = on.groupby(["platform", "ad"]).agg(
        開始投放=("date", "min"), 最後投放=("date", "max"), 投放天數=("date", "nunique"),
        花費=("spend", "sum"), 購買數=("purchases", "sum"), 購買金額=("revenue", "sum")).reset_index()
    g["ROAS"] = (g["購買金額"] / g["花費"]).round(2)
    g["估算淨貢獻"] = (g["購買金額"] * margin - g["花費"]).round()
    g["花費"] = g["花費"].round()
    g["購買金額"] = g["購買金額"].round()
    g["開始投放"] = g["開始投放"].dt.strftime("%Y-%m-%d")
    g["最後投放"] = g["最後投放"].dt.strftime("%Y-%m-%d")
    g = g.sort_values("估算淨貢獻", ascending=False).reset_index(drop=True)
    g.insert(0, "排名", range(1, len(g) + 1))
    g = g.rename(columns={"platform": "平台", "ad": "素材"})
    g.insert(0, "資料期間", f"{start:%Y-%m-%d}～{today:%Y-%m-%d}")
    g["平均商品毛利率"] = f"{margin:.0%}"

    notes = pd.DataFrame({"說明": [
        f"資料期間：{start:%Y-%m-%d}～{today:%Y-%m-%d}，五個平台每日匯出（逐字稿 12:10），跟投廣週報的一週分開算。",
        f"估算淨貢獻 = 購買金額 × 平均商品毛利率 {margin:.0%} − 廣告花費；{margin:.0%} 為估算值（AI 建議），"
        "在 config/rules.toml 的 [creative_profit] 調整，跟試算表「儀表板設定」一致。",
        "購買數、購買金額為各平台後台自行回報（R29）；加好友廣告看好友數，不列入（R35）。",
        "估算為負＝未回本，下月提案避免沿用；新素材是否「需觀察」以投廣週報標籤為準，網頁上不列排名（R31）。",
        "本表給下月提案參考（逐字稿 10:34、11:14）；預算調整以投廣週報建議為準（R32）。",
    ]})

    path = OUT / f"素材淨貢獻_{today:%Y-%m-%d}.xlsx"
    with pd.ExcelWriter(path) as w:
        g.to_excel(w, sheet_name="素材排行", index=False)
        notes.to_excel(w, sheet_name="說明", index=False)

    print(f"=== 素材淨貢獻 {start:%m/%d}–{today:%m/%d}（毛利率 {margin:.0%}）===")
    for _, r in g.iterrows():
        print(f"  {r['排名']:>2}. {r['平台']}｜{r['素材']}：{fmt_money(r['估算淨貢獻'])}（ROAS {r['ROAS']}）")
    print(f"\n已輸出：{path}")


if __name__ == "__main__":
    main()
