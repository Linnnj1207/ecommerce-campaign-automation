"""加碼追蹤（R32、R33）：每天檢查已加碼的素材。

用法：
    python src/scale_monitor.py --today 2026-11-27

讀 data/加碼紀錄.csv（行銷在平台調整預算後記一筆），對每支加碼素材：
（也可用 --decisions 讀 Apps Script 網頁的「投放決策紀錄」分頁匯出，只取「採納」的加碼）
- 加碼未滿 48 小時 → 「觀察中」
- 加碼後連續兩天 CPA 高於當天整體平均 → 「回原預算」
- 其餘 → 「維持加碼」
產出：outputs/加碼追蹤_2026-11-27.xlsx、outputs/加碼追蹤_2026-11-27.csv（給 n8n 寫回試算表「加碼追蹤」分頁）
"""
from __future__ import annotations

import argparse

import pandas as pd

from ads import load_ads
from common import DATA, OUT, fmt_money, load_config


def main():
    ap = argparse.ArgumentParser(description="加碼追蹤")
    ap.add_argument("--today", default="2026-11-27")
    ap.add_argument("--log", default=str(DATA / "加碼紀錄.csv"), help="加碼紀錄 CSV（日期、平台、素材、動作、原預算、新預算）")
    ap.add_argument("--decisions", help="網頁「投放決策紀錄」分頁匯出的 CSV；有給就用它取代 --log（只取採納的加碼）")
    args = ap.parse_args()
    today = pd.Timestamp(args.today)
    rules = load_config("rules.toml")["weekly"]

    if args.decisions:
        dec = pd.read_csv(args.decisions, encoding="utf-8-sig", dtype=str).fillna("")
        dec = dec[(dec["決定"] == "採納") & dec["系統建議"].str.contains("加碼")]
        # 同一支素材以最後一筆決定為準（網頁可改決定）
        dec = dec.drop_duplicates(subset=["週期", "平台", "素材"], keep="last")
        log = pd.DataFrame({
            "日期": pd.to_datetime(dec["時間"].str[:10]), "平台": dec["平台"], "素材": dec["素材"], "動作": "加碼",
            "原預算": pd.to_numeric(dec.get("原預算", ""), errors="coerce"),
            "新預算": pd.to_numeric(dec.get("新預算", ""), errors="coerce"),
        })
    else:
        log = pd.read_csv(args.log, encoding="utf-8-sig", parse_dates=["日期"])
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

    out = pd.DataFrame(rows, columns=["平台", "素材", "加碼日", "原預算", "新預算", "狀態", "說明", "每日 CPA"])
    out["更新時間"] = f"{today:%Y-%m-%d}"
    path = OUT / f"加碼追蹤_{today:%Y-%m-%d}.xlsx"
    out.to_excel(path, index=False)
    out.to_csv(path.with_suffix(".csv"), index=False, encoding="utf-8-sig")
    print(f"=== 加碼追蹤 {today:%Y-%m-%d} ===")
    for r in rows:
        print(f"[{r['狀態']}] {r['素材']}（{r['平台']}）：{r['說明']}\n    {r['每日 CPA']}")
    print(f"\n已輸出：{path}\n        {path.with_suffix('.csv')}")


if __name__ == "__main__":
    main()
