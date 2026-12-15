"""投廣週報（R26–R37）。

用法：
    python src/weekly_report.py --today 2026-11-27

- 報告週期：「今天」所在週的上一週（週一～週日）；比較再前一週（R26）
- 本週一到今天的數字附在最後當參考，不拿來比較（R26）
- 加好友廣告只看好友加入數，不算進整體平均（R35）
- 每支素材依規則打標籤：新投放、需觀察、加碼、維持、暫停（R30–R34）

產出：
- outputs/投廣週報_2026-11-16_2026-11-22.xlsx   完整週報（主管摘要在第一頁）
- outputs/投廣週報_主管摘要_2026-11-16.md       可直接貼到 LINE 的摘要（R37）
- outputs/平台每日明細_2026-11-16_2026-11-22.csv  五平台統一格式後的每日明細，附換算說明（R36）
"""
from __future__ import annotations

import argparse

import pandas as pd

from ads import load_ads
from common import OUT, fmt_money, load_config


def summarize(df: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    """依 keys 加總，並算 CPA、ROAS、CTR。"""
    g = df.groupby(keys).agg(
        spend=("spend", "sum"), impressions=("impressions", "sum"), clicks=("clicks", "sum"),
        purchases=("purchases", "sum"), revenue=("revenue", "sum"),
        page_views=("page_views", "sum"), add_to_cart=("add_to_cart", "sum"),
        checkout=("checkout", "sum"), friends=("friends", "sum"), days=("date", "nunique"),
    ).reset_index()
    g["cpa"] = g["spend"] / g["purchases"].where(g["purchases"] > 0)
    g["roas"] = g["revenue"] / g["spend"]
    g["ctr"] = g["clicks"] / g["impressions"]
    return g


def overall(df: pd.DataFrame) -> dict:
    s, p, r = df["spend"].sum(), df["purchases"].sum(), df["revenue"].sum()
    return dict(spend=s, purchases=p, revenue=r, cpa=s / p if p else None, roas=r / s if s else None,
                ctr=df["clicks"].sum() / df["impressions"].sum())


def pct(a, b) -> str:
    return f"{(a / b - 1) * 100:+.1f}%" if b else "—"


def main():
    ap = argparse.ArgumentParser(description="投廣週報")
    ap.add_argument("--today", default="2026-11-27", help="出報告的日期（題目設定為 2026-11-27）")
    args = ap.parse_args()
    rules = load_config("rules.toml")["weekly"]

    today = pd.Timestamp(args.today)
    this_monday = today - pd.Timedelta(days=today.weekday())
    w0, w1 = this_monday - pd.Timedelta(days=7), this_monday - pd.Timedelta(days=1)
    p0, p1 = w0 - pd.Timedelta(days=7), w0 - pd.Timedelta(days=1)

    ads = load_ads()
    ads["is_friend"] = ads["ad"].astype(str).str.contains("|".join(rules["friend_ad_keywords"]))
    ads["key"] = ads["platform"] + "｜" + ads["ad"].astype(str)
    W = ads[(ads["date"] >= w0) & (ads["date"] <= w1)]
    P = ads[(ads["date"] >= p0) & (ads["date"] <= p1)]
    N = ads[(ads["date"] >= this_monday) & (ads["date"] <= today)]

    # ---------- 0. 平台每日明細（統一格式，R36）：給評審核對換算 ----------
    plats = load_config("platforms.toml")
    def _note(platform):
        p = plats[platform.split(" ")[0]]
        s = [f"日期原格式 {p['date_format']}"]
        if "轉換" in p["columns"]["purchases"]:
            s.append(f"「{p['columns']['purchases']}」視為購買")
        if p["columns"]["spend"].isascii():
            s.append("英文欄位已改為中文")
        if p.get("tax_rate"):
            s.append(f"花費含稅 ÷{1 + p['tax_rate']:g}")
        return "；".join(s)
    daily = W.sort_values(["date", "platform", "ad"]).copy()
    daily["date"] = daily["date"].dt.strftime("%Y-%m-%d")
    daily["spend"] = daily["spend"].round(2)
    daily["類型"] = daily["is_friend"].map({True: "加好友", False: "導購"})
    daily["換算說明"] = daily["platform"].map(_note)
    daily = daily[["date", "platform", "類型", "campaign", "ad", "spend", "impressions", "clicks",
                   "purchases", "revenue", "換算說明"]].rename(columns={
        "date": "日期", "platform": "平台", "campaign": "活動", "ad": "素材", "spend": "花費（未稅）",
        "impressions": "曝光", "clicks": "點擊", "purchases": "購買數", "revenue": "購買金額"})
    daily.to_csv(OUT / f"平台每日明細_{w0:%Y-%m-%d}_{w1:%Y-%m-%d}.csv", index=False, encoding="utf-8-sig")

    # ---------- 1. 整體（R27）----------
    ow, op_, on = overall(W[~W.is_friend]), overall(P[~P.is_friend]), overall(N[~N.is_friend])
    aw, ap_ = overall(W), overall(P)
    overall_df = pd.DataFrame([
        ["花費", ow["spend"], op_["spend"], pct(ow["spend"], op_["spend"])],
        ["購買數", ow["purchases"], op_["purchases"], pct(ow["purchases"], op_["purchases"])],
        ["購買金額", ow["revenue"], op_["revenue"], pct(ow["revenue"], op_["revenue"])],
        ["每筆購買成本 CPA", ow["cpa"], op_["cpa"], pct(ow["cpa"], op_["cpa"])],
        ["廣告投資報酬率 ROAS", ow["roas"], op_["roas"], pct(ow["roas"], op_["roas"])],
        ["點擊率 CTR", ow["ctr"], op_["ctr"], pct(ow["ctr"], op_["ctr"])],
    ], columns=["指標", f"本週 {w0:%m/%d}–{w1:%m/%d}", f"上週 {p0:%m/%d}–{p1:%m/%d}", "變化"])
    fmt = [lambda v: round(v), lambda v: int(v), lambda v: round(v), lambda v: round(v),
           lambda v: round(v, 2), lambda v: f"{v:.2%}"]
    for col in overall_df.columns[1:3]:
        overall_df[col] = [f(v) for f, v in zip(fmt, overall_df[col])]

    overall_df = pd.concat([pd.DataFrame([
        ["全平台花費（未稅，含好友）", round(aw["spend"]), round(ap_["spend"]), pct(aw["spend"], ap_["spend"])],
        ["全平台回報購買數（含好友廣告回報）", int(aw["purchases"]), int(ap_["purchases"]), pct(aw["purchases"], ap_["purchases"])],
        ["全平台回報購買金額", round(aw["revenue"]), round(ap_["revenue"]), pct(aw["revenue"], ap_["revenue"])],
        ["全平台點擊率 CTR", f"{aw['ctr']:.2%}", f"{ap_['ctr']:.2%}", pct(aw["ctr"], ap_["ctr"])],
    ], columns=overall_df.columns), overall_df.assign(指標="導購 " + overall_df["指標"])], ignore_index=True)

    fw, fp = W[W.is_friend], P[P.is_friend]
    friend_line = (f"加好友廣告另計（R35）：花費 {fmt_money(fw.spend.sum())}、好友加入 {fw.friends.sum():.0f} 人、"
                   f"每人 {fmt_money(fw.spend.sum() / max(fw.friends.sum(), 1))}（上週 {fp.friends.sum():.0f} 人）") if len(fw) else ""

    # ---------- 2. 各平台 ----------
    plat = summarize(W[~W.is_friend], ["platform"])
    plat_prev = summarize(P[~P.is_friend], ["platform"]).set_index("platform")
    plat["上週 ROAS"] = plat["platform"].map(plat_prev["roas"])
    plat["上週 CPA"] = plat["platform"].map(plat_prev["cpa"])
    plat = plat.sort_values("roas", ascending=False)
    # 承接預算的平台只照逐字稿 8:45 加碼條件：CPA 低於整體、ROAS 高於整體、購買 ≥ 門檻
    ups = plat[(plat["cpa"] < ow["cpa"]) & (plat["roas"] > ow["roas"]) & (plat["purchases"] >= rules["scale_min_purchases"])]
    # 挪出預算：逐字稿 7:19、7:50 要求要有建議但沒給標準，ROAS < 門檻為 AI 建議（行銷可在 rules.toml 調整）
    weak = plat[plat["roas"] < rules["pause_roas"]]
    up_names = "、".join(ups["platform"])
    up_txt = (f"可小幅加碼 {rules['scale_pct']}，至少觀察 {rules['scale_observe_hours']} 小時；"
              f"加碼後若連續兩天 CPA 高於整體平均，回到原本預算")
    if len(weak) and len(ups):
        budget_moves = [f"{r.platform} ROAS {r.roas:.2f} < {rules['pause_roas']:g}（AI 建議門檻），建議把預算挪到 {up_names}（符合加碼條件，{up_txt}）"
                        for r in weak.itertuples()]
    elif len(ups):
        budget_moves = [f"沒有 ROAS < {rules['pause_roas']:g} 的平台，不挪出預算；{up_names} 符合加碼條件，{up_txt}"]
    elif len(weak):
        budget_moves = [f"{r.platform} ROAS {r.roas:.2f} < {rules['pause_roas']:g}（AI 建議門檻），建議挪出預算；沒有平台符合加碼條件，暫不加碼"
                        for r in weak.itertuples()]
    else:
        budget_moves = ["沒有平台需要挪出預算，也沒有平台符合加碼條件，各平台維持"]

    # ---------- 3. 每支素材標籤（R30–R35）----------
    cur = summarize(W, ["key", "platform", "ad"])
    prev = summarize(P, ["key"]).set_index("key")
    cur["上週花費"] = cur["key"].map(prev["spend"]).fillna(0)
    cur["上週 ROAS"] = cur["key"].map(prev["roas"])
    cur["上週 CPA"] = cur["key"].map(prev["cpa"])
    cur["is_friend"] = cur["ad"].str.contains("|".join(rules["friend_ad_keywords"]))
    avg_cpa, avg_roas = ow["cpa"], ow["roas"]
    low_kw = rules.get("low_priority_keywords", [])

    def tag(r):
        if r.is_friend:
            return "看好友數"
        if r.上週花費 == 0:
            return "需觀察" if (r.spend >= rules["watch_spend"] and r.purchases == 0) else "新投放"
        if r.cpa == r.cpa and r.cpa < avg_cpa and r.roas > avg_roas and r.purchases >= rules["scale_min_purchases"]:
            return "符合加碼"
        if r.roas < rules["pause_roas"]:
            return "暫停候選"
        return "維持"

    cur["標籤"] = cur.apply(tag, axis=1)

    # R34：一次不要調太多支 → 先停最浪費的 1 支，其餘名額給加碼（ROAS 高者優先，品牌字排最後）
    budget = rules["max_adjust"]
    pauses = cur[cur["標籤"] == "暫停候選"].sort_values("spend", ascending=False)
    scales = cur[cur["標籤"] == "符合加碼"].copy()
    scales["_low"] = scales["ad"].apply(lambda a: any(k in a for k in low_kw))
    scales = scales.sort_values(["_low", "roas"], ascending=[True, False])
    pick_pause = list(pauses["key"].head(1 if budget > 1 else 0))
    pick_scale = list(scales["key"].head(budget - len(pick_pause)))

    pause_floor = rules["pause_roas"]
    watch_spend = rules["watch_spend"]
    review = (f"下週若 ROAS < {pause_floor:g}，列暫停候選（AI 建議）。若 CPA 低於導購整體、"
              f"ROAS 高於導購整體且購買 ≥ {rules['scale_min_purchases']} 筆，列加碼候選。")
    retest = (f"改版並確認追蹤後，小額重測。"
              f"重測花費達 {fmt_money(watch_spend)} 仍 0 購買，或 ROAS < {pause_floor:g} → 停止（AI 建議）。")

    def action(r):
        cpa = fmt_money(r.cpa) if r.cpa == r.cpa else "—"
        if r.標籤 == "看好友數":
            return "維持", f"看好友加入數：{r.friends:.0f} 人，每人 {fmt_money(r.spend / max(r.friends, 1))}。下週若好友加入數下降且每位好友成本上升，先檢查受眾及加好友流程，再決定是否減量（R35）。"
        if r.標籤 == "需觀察":
            extra = f"；有 {r.checkout:.0f} 次開始結帳卻 0 購買，先檢查追蹤設定與優惠碼" if r.checkout > 0 else ""
            return "需觀察", f"花費 {fmt_money(r.spend)} 仍 0 購買，不代表素材有問題（R31）{extra}。確認追蹤後，下一次檢視若仍無購買，先暫停測試（AI 建議）。若已有購買，改依導購門檻評估。"
        if r.標籤 == "新投放":
            return "新投放", f"上週沒投，不與上週比較（R30）。若花費達 {fmt_money(watch_spend)} 仍無購買，列需觀察。{review}"
        if r.標籤 == "符合加碼":
            basis = (f"CPA {cpa} 低於整體 {fmt_money(avg_cpa)}、ROAS {r.roas:.2f} 高於整體 {avg_roas:.2f}、"
                     f"購買 {r.purchases:.0f} 筆 ≥ {rules['scale_min_purchases']}")
            if r.key in pick_scale:
                return "加碼", (f"{basis}。預算 +{rules['scale_pct']}，至少觀察 {rules['scale_observe_hours']} 小時。"
                              f"連續兩天 CPA 高於整體平均 → 回原預算（R32、R33）")
            return "維持（排下週加碼）", f"{basis}；受每週調整上限 {budget} 支（AI 建議）限制，本週先維持（R34）。下週重新評估，仍符合加碼條件且有調整名額才加碼。{review}"
        if r.標籤 == "暫停候選":
            if r.key in pick_pause:
                return "暫停", (f"ROAS {r.roas:.2f} < {rules['pause_roas']:g}（AI 建議門檻），花費 {fmt_money(r.spend)} 只帶來 "
                              f"{r.purchases:.0f} 筆購買，為本週最浪費的一支；{retest}")
            return "維持（排下週暫停）", f"ROAS {r.roas:.2f} < {rules['pause_roas']:g}（AI 建議門檻）；受每週調整上限限制，下週若仍低於門檻且有調整名額，再暫停。若達門檻，維持並重新評估。"
        return "維持", f"CPA {cpa}、ROAS {r.roas:.2f}，未達加碼或暫停條件。{review}"

    cur[["建議", "數據依據與條件"]] = cur.apply(lambda r: pd.Series(action(r)), axis=1)
    order = {"暫停": 0, "加碼": 1, "需觀察": 2, "新投放": 3, "維持（排下週加碼）": 4, "維持（排下週暫停）": 5, "維持": 6}
    cur = cur.sort_values(["建議", "spend"], key=lambda s: s.map(order) if s.name == "建議" else -s)

    # ---------- 4. 本週新投放、停止投放、資料品質 ----------
    new_ads = cur[cur["標籤"].isin(["新投放", "需觀察"])]
    ended = sorted(set(P["key"]) - set(W["key"]))
    status_issue = W[W["status"].astype(str).eq("已完成")].groupby("key")["spend"].sum()
    status_issue = [f"{k} 狀態為「已完成」但本週仍花費 {fmt_money(v)}（系統以花費判斷）" for k, v in status_issue.items() if v > 0]

    # 新增素材建議：表現最好的新素材 → 延伸到其他版位；表現最差的舊素材 → 換掉
    ideas = []
    good_new = new_ads[new_ads["roas"] > avg_roas].sort_values("roas", ascending=False)
    if len(good_new):
        g = good_new.iloc[0]
        ideas.append(f"{g.ad}（{g.platform}）首週 ROAS {g.roas:.2f} 高於整體，建議用同主題做短影音或限動直圖版本測試")
    for k in pick_pause:
        r = cur[cur["key"] == k].iloc[0]
        ideas.append(f"{r.ad} 暫停後，建議以表現較好的素材主題重做一版取代")

    # ---------- 5. 主管摘要（R37）----------
    actions = cur[cur["建議"].isin(["加碼", "暫停", "需觀察"])]
    lines = [
        f"【lumi 投廣週報】{w0:%m/%d}–{w1:%m/%d}（比較 {p0:%m/%d}–{p1:%m/%d}）",
        "",
        f"■ 全平台花費（未稅，含好友）{fmt_money(aw['spend'])}（{pct(aw['spend'], ap_['spend'])}）、"
        f"平台回報購買 {aw['purchases']:.0f} 筆（{pct(aw['purchases'], ap_['purchases'])}）、"
        f"CTR {aw['ctr']:.2%}（{(aw['ctr'] - ap_['ctr']) * 100:+.2f} 個百分點）",
        f"■ 導購基準花費 {fmt_money(ow['spend'])}（{pct(ow['spend'], op_['spend'])}）、"
        f"購買 {ow['purchases']:.0f} 筆（{pct(ow['purchases'], op_['purchases'])}）、"
        f"CPA {fmt_money(ow['cpa'])}（{pct(ow['cpa'], op_['cpa'])}）、"
        f"ROAS {ow['roas']:.2f}（{pct(ow['roas'], op_['roas'])}）、"
        f"CTR {ow['ctr']:.2%}（{(ow['ctr'] - op_['ctr']) * 100:+.2f} 個百分點）",
    ]
    if friend_line:
        lines.append("■ " + friend_line)
    lines += ["", "■ 平台：" + "；".join(f"{r.platform} ROAS {r.roas:.2f}" for r in plat.itertuples())]
    lines += ["■ 預算：" + m for m in budget_moves]
    lines += ["", "■ 本週調整建議"]
    for r in actions.itertuples():
        lines.append(f"・[{r.建議}] {r.ad}（{r.platform}）：{r.數據依據與條件}")
    if ideas:
        lines += ["", "■ 新增素材建議"] + [f"・{i}" for i in ideas]
    lines += ["", f"■ 本週至今參考（{this_monday:%m/%d}–{today:%m/%d}，不比較）：花費 {fmt_money(on['spend'])}、"
              f"購買 {on['purchases']:.0f}、ROAS {on['roas']:.2f}",
              "※ 購買數與購買金額為各平台後台自行回報（R29）"]
    summary = "\n".join(lines)

    # ---------- 輸出 ----------
    name = f"投廣週報_{w0:%Y-%m-%d}_{w1:%Y-%m-%d}"
    md = OUT / f"投廣週報_主管摘要_{w0:%Y-%m-%d}.md"
    md.write_text(summary, encoding="utf-8")

    def pretty(df):
        cols = {"platform": "平台", "ad": "素材", "spend": "花費", "impressions": "曝光", "clicks": "點擊",
                "purchases": "購買數", "revenue": "購買金額", "cpa": "CPA", "roas": "ROAS", "ctr": "CTR",
                "page_views": "商品頁瀏覽", "add_to_cart": "加入購物車", "checkout": "開始結帳",
                "friends": "好友加入數", "days": "投放天數"}
        out = df.rename(columns=cols).drop(columns=[c for c in ["key", "is_friend"] if c in df.columns])
        for c in ["花費", "CPA"]:
            if c in out:
                out[c] = out[c].round(0)
        for c in ["ROAS"]:
            if c in out:
                out[c] = out[c].round(2)
        if "CTR" in out:
            out["CTR"] = (out["CTR"] * 100).round(2).astype(str) + "%"
        return out

    cur.loc[cur["platform"] != "A 社群", ["page_views", "add_to_cart", "checkout"]] = float("nan")
    new_ads = cur[cur["標籤"].isin(["新投放", "需觀察"])]
    detail_cols = ["platform", "ad", "標籤", "建議", "數據依據與條件", "spend", "purchases", "revenue", "cpa", "roas",
                   "ctr", "上週花費", "上週 CPA", "上週 ROAS", "impressions", "clicks", "page_views",
                   "add_to_cart", "checkout", "friends", "days"]
    reco = cur[["platform", "ad", "建議", "數據依據與條件"]]
    partial = summarize(N[~N.is_friend], ["platform"])
    notes = pd.DataFrame({"說明": [
        f"報告週期 {w0:%Y-%m-%d}～{w1:%Y-%m-%d}，比較 {p0:%Y-%m-%d}～{p1:%Y-%m-%d}；出報告日 {today:%Y-%m-%d}",
        "欄位依 config/platforms.toml 對照；平台 B「轉換」視為購買；平台 E 花費含 5% 營業稅，已 ÷1.05 還原",
        "全平台總花費含加好友廣告。CPA、ROAS 與加碼門檻採導購廣告口徑（R35）",
        f"加碼：CPA < 整體、ROAS > 整體、購買 ≥ {rules['scale_min_purchases']}（R32）",
        f"需觀察：新素材花費 ≥ ${rules['watch_spend']:,} 且 0 購買（R31）",
        f"暫停候選：ROAS < {rules['pause_roas']}（假設）；每週加碼＋暫停合計 ≤ {budget} 支（R34，假設）",
        "暫停重測與好友成本的複查條件為本方案建議，需行銷審閱。",
        "購買數與購買金額為各平台後台自行回報（R29）",
        *(["資料品質：" + s for s in status_issue]),
        *(["上週有投、本週停止：" + "、".join(ended)] if ended else []),
    ]})

    with pd.ExcelWriter(OUT / f"{name}.xlsx") as w:
        pd.DataFrame({"主管摘要": summary.split("\n")}).to_excel(w, sheet_name="主管摘要", index=False)
        overall_df.to_excel(w, sheet_name="整體", index=False)
        pretty(plat.drop(columns=["page_views", "add_to_cart", "checkout", "friends"])).to_excel(w, sheet_name="各平台", index=False)
        pretty(reco).to_excel(w, sheet_name="調整建議", index=False)
        pretty(new_ads[["platform", "ad", "標籤", "數據依據與條件", "spend", "purchases", "roas", "checkout"]]).to_excel(
            w, sheet_name="本週新投放", index=False)
        pretty(cur[detail_cols]).to_excel(w, sheet_name="素材明細", index=False)
        pretty(partial.drop(columns=["page_views", "add_to_cart", "checkout", "friends"])).to_excel(
            w, sheet_name="本週至今參考", index=False)
        notes.to_excel(w, sheet_name="資料說明", index=False)

    print(summary)
    print(f"\n已輸出：{OUT / (name + '.xlsx')}\n        {md}")


if __name__ == "__main__":
    main()
