"""加碼追蹤（R32、R33）：每天檢查已加碼的素材。

用法：
    python src/scale_monitor.py --today 2026-11-27

讀 data/加碼紀錄.csv（行銷在平台調整預算後記一筆），對每支加碼素材：
- 加碼未滿 48 小時 → 「觀察中」
- 加碼後連續兩天 CPA 高於當天整體平均 → 「回原預算」
- 其餘 → 「維持加碼」
產出：outputs/加碼追蹤_2026-11-27.xlsx
"""
from __future__ import annotations

import argparse

import pandas as pd

from ads import load_ads
from common import DATA, OUT, fmt_money, load_config


def main():
    ap = argparse.ArgumentParser(description="加碼追蹤")
    ap.add_argument("--today", default="2026-11-27")
    args = ap.parse_args()
    today = pd.Timestamp(args.today)
    rules = load_config("rules.toml")["weekly"]

    log = pd.read_csv(DATA / "加碼紀錄.csv", encoding="utf-8-sig", parse_dates=["日期"])
    log = log[log["動作"] == "加碼"]
    ads = load_ads()
    ads = ads[~ads["ad"].astype(str).str.contains("|".join(rules["friend_ad_keywords"]))]
    daily_avg = ads.groupby("date").apply(lambda d: d["spend"].sum() / d["purchases"].sum(), include_groups=False)

    rows = []
    for r in log.itertuples():
        d = ads[(ads["platform"] == r.平台) & (ads["ad"] == r.素材) & (ads["date"] > r.日期) & (ads["date"] <= today)]
        d = d.groupby("date")[["spend", "purchases"]].sum()
        d["cpa"] = d["spend"] / d["purchases"].where(d["purchases"] > 0)
        d["整體平均 CPA"] = d.index.map(daily_avg)
        d["高於平均"] = d["cpa"].isna() | (d["cpa"] > d["整體平均 CPA"])  # 0 購買視為高於平均
        consecutive = d.index.to_series().diff().eq(pd.Timedelta(days=1))
        streak = d["高於平均"] & d["高於平均"].shift(fill_value=False) & consecutive
        hours = (today - r.日期).days * 24
        if hours < rules["scale_observe_hours"]:
            status, why = "觀察中", f"加碼 {hours} 小時，未滿 {rules['scale_observe_hours']} 小時"
        elif streak.any():
            day = streak[streak].index[0]
            status, why = "回原預算", f"{day - pd.Timedelta(days=1):%m/%d}–{day:%m/%d} 連續兩天 CPA 高於整體平均，請調回 {fmt_money(r.原預算)}（R33）"
        else:
            status, why = "維持加碼", "加碼後沒有連續兩天 CPA 高於整體平均"
        daily = "；".join(f"{i:%m/%d} CPA {fmt_money(v.cpa) if v.cpa == v.cpa else '無購買'}"
                         f"（平均 {fmt_money(v['整體平均 CPA'])}）" for i, v in d.iterrows())
        rows.append({"平台": r.平台, "素材": r.素材, "加碼日": f"{r.日期:%Y-%m-%d}", "原預算": r.原預算,
                     "新預算": r.新預算, "狀態": status, "說明": why, "每日 CPA": daily})

    out = pd.DataFrame(rows)
    path = OUT / f"加碼追蹤_{today:%Y-%m-%d}.xlsx"
    out.to_excel(path, index=False)
    print(f"=== 加碼追蹤 {today:%Y-%m-%d} ===")
    for r in rows:
        print(f"[{r['狀態']}] {r['素材']}（{r['平台']}）：{r['說明']}\n    {r['每日 CPA']}")
    print(f"\n已輸出：{path}")


if __name__ == "__main__":
    main()
