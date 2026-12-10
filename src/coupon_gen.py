"""優惠碼產生器（R08、R10–R17）。

用法：
    python src/coupon_gen.py                  # 預設讀 data/提案_2026-12_AI草稿.csv（系統產出、含主管核准結果）
    python src/coupon_gen.py --proposals data/提案_2026-12.csv   # 舊示範提案，僅供對照

規則：
- 只處理「審核通過」的提案（R08）；草稿、待審、退回一律不產碼
  審核狀態以活動主檔為準（LINE 審核只回寫主檔）；沒設定主檔時才用提案 CSV 的欄位
- 只有需要結帳輸入的類型才產碼（R10）；其他類型列出「不需產碼」
- 碼 = lumi + 代碼關鍵字，無空格，只能中文或半形英數（R12）
- 與歷史碼（規劃表、訂單匯出）或本批重複時，自動加上年月尾碼並標示（R14）
- 可用次數、每會員限用、到期日由活動規則帶出，不手填（R13）
- 先算「最慘疊加毛利」，決定可否與自動折扣併用（R16）

產出：
- outputs/優惠碼_2026-12.txt          直接貼進官網後台的一串碼（半形逗號分隔）
- outputs/優惠碼設定_2026-12.xlsx     每碼的設定值、試算結果、略過清單
- outputs/2026年優惠規劃_更新.xlsx     已核准提案登記回規劃表（R09）
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import pandas as pd

from common import OUT, ROOT, load_config, load_orders, load_products, load_promotions, parse_discount
from margin import auto_discounts, worst_case
from master_sheet import sync_master


def main():
    ap = argparse.ArgumentParser(description="優惠碼產生器")
    ap.add_argument("--proposals", default="data/提案_2026-12_AI草稿.csv",
                    help="提案 CSV（預設與 run_all.py、creative_gen.py 相同，用系統產出的 AI 草稿）")
    ap.add_argument("--master", help="活動主檔匯出的 xlsx／csv（沒連 Google 試算表時用；預設讀 LUMI_SHEET_ID）")
    ap.add_argument("--job-result", type=Path, help="本次產碼結果 JSON（給 n8n 使用）")
    args = ap.parse_args()

    rules = load_config("rules.toml")
    cr, mr = rules["coupon"], rules["margin"]
    pattern = re.compile(cr["pattern"])

    path = Path(args.proposals)
    path = path if path.is_absolute() else ROOT / path
    props = pd.read_csv(path, encoding="utf-8-sig", dtype=str).fillna("")
    props = sync_master(props, args.master, task="產碼")  # R08：審核狀態以活動主檔為準
    for c in ["開始日", "結束日"]:
        props[c] = pd.to_datetime(props[c])
    month = props["開始日"].min().strftime("%Y-%m")

    promos = load_promotions()
    products = load_products()
    orders = load_orders()
    history = set(promos["代碼／前綴"]) | set(orders["優惠代碼"])
    history.discard("")

    codes, skipped, used_now = [], [], set()
    for p in props.to_dict("records"):
        if p["審核狀態"] != "審核通過":
            skipped.append({"提案": p["提案編號"], "活動": p["活動名稱"], "原因": f"審核狀態為「{p['審核狀態']}」，未核准不產碼（R08）"})
            continue
        if p["優惠類型"] not in cr["code_types"]:
            skipped.append({"提案": p["提案編號"], "活動": p["活動名稱"], "原因": f"{p['優惠類型']}由網站自動套用，不需產碼（R10）"})
            continue

        # ---- 產碼與檢核 ----
        keyword = re.sub(r"\s+", "", p["代碼關鍵字"])
        code = cr["prefix"] + keyword
        note = []
        if code in history or code in used_now:
            new = code + p["開始日"].strftime("%y%m")
            note.append(f"「{code}」已使用過，改為「{new}」（R14）")
            code = new
        if not pattern.match(code) or code in history or code in used_now:
            skipped.append({"提案": p["提案編號"], "活動": p["活動名稱"],
                            "原因": f"碼「{code}」格式不符或仍重複，請修改代碼關鍵字（R12、R14）"})
            continue

        # ---- 依活動規則帶出設定（R13）----
        limits = cr["limits"][p["優惠類型"]]
        expire = f"{p['結束日']:%Y-%m-%d} {cr['expire_time']}"

        # ---- 最慘疊加毛利（R16）----
        rule = parse_discount(p["優惠內容"], p["優惠類型"])
        if rule is None:
            skipped.append({"提案": p["提案編號"], "活動": p["活動名稱"], "原因": "優惠內容無法解析，請改寫成「滿 $X 折 $Y」或「N 折」"})
            continue
        commission = rules["koc"]["commission_rate"] if p["優惠類型"] == "KOC 碼" else 0.0
        autos, unparsed = auto_discounts(promos, cr["auto_types"], p["開始日"], p["結束日"], extra=props)
        kw = dict(products=products, store_credit=mr["store_credit"], max_qty=mr["max_qty"],
                  commission_rate=commission)
        stacked = worst_case(rule, autos, p["開始日"], p["結束日"], stack=True, **kw)
        alone = worst_case(rule, autos, p["開始日"], p["結束日"], stack=False, **kw)

        reason = None
        if alone["毛利率"] is None or stacked["毛利率"] is None:
            reason = "沒有符合使用門檻的試算購物籃，請確認門檻與適用商品"
        elif alone["毛利率"] < mr["red"]:
            reason = f"即使不併用，試算毛利率仍為 {alone['毛利率']:.2%}，請退回提案"
        elif unparsed:
            reason = "重疊自動折扣無法解析，請確認後重新產碼：" + "、".join(unparsed)
        if reason:
            skipped.append({"提案": p["提案編號"], "活動": p["活動名稱"], "原因": reason})
            continue

        if not autos:
            decision, why = "可", "活動期間沒有自動折扣，不會疊加"
        elif stacked["毛利率"] >= mr["green"]:
            decision, why = "可", f"併用最慘仍有 {stacked['毛利率']:.0%} ≥ {mr['green']:.0%}"
        else:
            decision, why = "不可", f"併用最慘只剩 {stacked['毛利率']:.0%} < {mr['green']:.0%}，設為不可併用"
        light = "黃燈" if alone["毛利率"] < mr["green"] else "綠燈"
        used_now.add(code)
        codes.append({
            "優惠碼": code, "提案": p["提案編號"], "活動": p["活動名稱"], "類型": p["優惠類型"],
            "優惠內容": p["優惠內容"],
            "開始": f"{p['開始日']:%Y-%m-%d} 00:00", "到期": expire,
            "每碼可用次數": limits["uses_per_code"], "每會員限用次數": limits["uses_per_member"],
            "可否與自動折扣併用": decision, "判斷依據": why,
            "期間重疊的自動折扣": "、".join(sorted({a["名稱"] for a in autos})) or "無",
            "併用最慘毛利率": round(stacked["毛利率"], 3), "併用最慘情境": stacked["說明"],
            "不併用最慘毛利率": round(alone["毛利率"], 3), "不併用燈號": light,
            "備註": "；".join(note),
        })

    codes_df = pd.DataFrame(codes) if codes else pd.DataFrame(columns=["優惠碼", "提案"])
    skipped_df = pd.DataFrame(skipped, columns=["提案", "活動", "原因"])

    # ---- 輸出 ----
    txt = OUT / f"優惠碼_{month}.txt"
    txt.write_text(",".join(codes_df["優惠碼"]) if len(codes_df) else "", encoding="utf-8")
    xlsx = OUT / f"優惠碼設定_{month}.xlsx"
    with pd.ExcelWriter(xlsx) as w:
        codes_df.to_excel(w, sheet_name="優惠碼設定", index=False)
        skipped_df.to_excel(w, sheet_name="未產碼提案", index=False)

    # R09：核准的提案登記回優惠規劃表（另存新檔，不覆蓋原檔）
    code_of = {c["提案"]: c for c in codes}
    ready = ~props["優惠類型"].isin(cr["code_types"]) | props["提案編號"].isin(code_of)
    approved = props[(props["審核狀態"] == "審核通過") & ready]
    new_rows = pd.DataFrame({
        "編號": approved["提案編號"], "優惠名稱": approved["活動名稱"], "優惠類型": approved["優惠類型"],
        "開始日": approved["開始日"], "結束日": approved["結束日"], "檔期狀態": "未開始",
        "對象": approved["對象"], "優惠內容": approved["優惠內容"], "門檻": approved["門檻"],
        "需優惠碼": approved["提案編號"].map(lambda x: "是" if x in code_of else "否"),
        "代碼／前綴": approved["提案編號"].map(lambda x: code_of.get(x, {}).get("優惠碼")),
        "每碼可用次數": approved["提案編號"].map(lambda x: code_of.get(x, {}).get("每碼可用次數")),
        "每會員限用次數": approved["提案編號"].map(lambda x: code_of.get(x, {}).get("每會員限用次數")),
        "可否與自動折扣併用": approved["提案編號"].map(lambda x: code_of.get(x, {}).get("可否與自動折扣併用", "—")),
        "主標": approved["主標"], "副標": approved["副標"], "審核狀態": "審核通過", "備註": "系統登記",
    })
    pd.concat([promos, new_rows], ignore_index=True).to_excel(OUT / "2026年優惠規劃_更新.xlsx", index=False)

    if args.job_result:
        args.job_result.write_text(
            json.dumps({"codes": codes, "skipped": skipped}, ensure_ascii=False),
            encoding="utf-8",
        )

    print(f"\n=== {month} 優惠碼 ===")
    print("貼進官網後台：", txt.read_text(encoding="utf-8") or "（無）")
    for c in codes:
        print(f"\n{c['優惠碼']}（{c['活動']}）")
        print(f"  每碼 {c['每碼可用次數']}｜每會員 {c['每會員限用次數']}｜到期 {c['到期']}")
        print(f"  併用自動折扣：{c['可否與自動折扣併用']}（{c['判斷依據']}）")
        print(f"  最慘情境：{c['併用最慘情境']}")
        if c["備註"]:
            print(f"  備註：{c['備註']}")
    print("\n未產碼：")
    for s in skipped:
        print(f"  {s['提案']} {s['活動']}：{s['原因']}")
    print(f"\n已輸出：{txt}\n        {xlsx}\n        {OUT / '2026年優惠規劃_更新.xlsx'}")


if __name__ == "__main__":
    main()
