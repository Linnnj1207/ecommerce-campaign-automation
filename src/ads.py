"""讀取五個廣告平台的每日匯出，依 config/platforms.toml 整理成同一套欄位（R36）。"""
from __future__ import annotations

import pandas as pd

from common import DATA, find_file, load_config

STD = ["date", "platform", "campaign", "ad", "status", "spend", "impressions", "clicks",
       "purchases", "revenue", "page_views", "add_to_cart", "checkout", "friends"]
NUMERIC = ["spend", "impressions", "clicks", "purchases", "revenue",
           "page_views", "add_to_cart", "checkout", "friends"]


def load_ads() -> pd.DataFrame:
    platforms = load_config("platforms.toml")
    frames = []
    for key, p in platforms.items():
        path = find_file(p["file"], DATA / "廣告平台匯出")
        raw = pd.read_csv(path, encoding="utf-8-sig")
        missing = [v for v in p["columns"].values() if v and v not in raw.columns]
        if missing:
            raise ValueError(f"平台{key}（{p['name']}）的匯出檔少了欄位：{missing}\n"
                             f"請到 config/platforms.toml 更新 [{key}.columns] 的對照。")
        df = pd.DataFrame()
        for std, src in p["columns"].items():
            df[std] = raw[src] if src else pd.NA
        df["date"] = pd.to_datetime(df["date"].astype(str), format=p["date_format"])
        df["platform"] = f"{key} {p['name']}"
        for c in NUMERIC:
            df[c] = pd.to_numeric(df[c], errors="coerce")
        if p.get("tax_rate"):
            df["spend"] = df["spend"] / (1 + p["tax_rate"])  # 含稅還原
        frames.append(df[STD])
    return pd.concat(frames, ignore_index=True)
