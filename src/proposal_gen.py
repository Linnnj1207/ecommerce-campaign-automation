"""活動提案產生器（R01–R04、R06、R07）。

用法：
    python src/proposal_gen.py --month 2026-12
    python src/proposal_gen.py --month 2026-12 --from-json data/AI回應/提案_AI回應_2026-12.json   # 不呼叫 API，用存下來的回應重算

分工（計畫書第六節「程式判斷、AI 寫字」）：
- 程式：讀訂單、成本、優惠規劃表，算出上月熱銷／滯銷、冷門課程、常見購物籃、下月既有檔期（R02）
- Gemini：依這些資料發想 4–6 個提案，寫名稱、優惠、主副標、色系、模特、平台，並挑 3 種購買組合（R01、R03）
- 程式：用成本表算每個組合的毛利，再算「最慘疊加毛利」打燈號（R04、R06、R07）；
        不合規則（格式、重複碼、紅燈、沿用被退回的內容…）就把錯誤丟回 Gemini 修正

產出：
- data/提案_2026-12_AI草稿.csv        與 data/提案_2026-12.csv 同格式（前 14 欄相同），可直接給 coupon_gen.py
- data/AI回應/提案_AI回應_2026-12.json    Gemini 的原始回應，可用 --from-json 重算

所有提案的審核狀態都是「草稿」（R05）。行銷挑選修改後改成「待審」，主管核准改成「審核通過」，
之後執行 python src/coupon_gen.py --proposals data/提案_2026-12_AI草稿.csv 才會產碼（R08）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import time
from pathlib import Path

import pandas as pd

from common import (OUT, ROOT, ITEM_RE, cost_table_on, load_config, load_orders, load_products,
                    load_promotions, order_lines, parse_discount)
from margin import auto_discounts

# 與 data/提案_2026-12.csv 相同的前 14 欄，coupon_gen.py 依這些欄位名稱讀取
BASE_COLS = ["提案編號", "活動名稱", "優惠類型", "開始日", "結束日", "對象", "優惠內容", "門檻",
             "代碼關鍵字", "投放平台", "主標", "副標", "審核狀態", "主管意見"]


# ============================================================
# 1. 程式先整理事實（R02）
# ============================================================

def _month_window(start: pd.Timestamp, data_end: pd.Timestamp) -> tuple[pd.Timestamp, pd.Timestamp, int]:
    end = min(start + pd.offsets.MonthEnd(0), data_end)
    return start, end, (end - start).days + 1


def build_context(month_start: pd.Timestamp, rules: dict) -> dict:
    products, promos, orders = load_products(), load_promotions(), load_orders()
    month_end = month_start + pd.offsets.MonthEnd(0)
    catalog = cost_table_on(products, month_start)
    data_end = orders["下單時間"].max().normalize()

    done = orders[orders["訂單狀態"] == "已完成"].copy()
    lines = order_lines(done, products)
    last_s, last_e, last_days = _month_window(month_start - pd.offsets.MonthBegin(1), data_end)
    prev_s, prev_e, prev_days = _month_window(month_start - pd.offsets.MonthBegin(2), data_end)

    def daily(s, e, days):
        m = lines[(lines["下單時間"] >= s) & (lines["下單時間"] < e + pd.Timedelta(days=1))]
        return m.groupby("品號")["數量"].sum() / days

    d_last, d_prev = daily(last_s, last_e, last_days), daily(prev_s, prev_e, prev_days)
    trend = []
    for sku, p in catalog.iterrows():
        if p["售價"] <= 0:
            continue
        a, b = float(d_last.get(sku, 0)), float(d_prev.get(sku, 0))
        trend.append({"品號": sku, "品名": p["品名"], "類別": p["類別"],
                      f"{last_s:%m}月日均": round(a, 1), f"{prev_s:%m}月日均": round(b, 1),
                      "變化": f"{(a / b - 1):+.0%}" if b else "新上架"})

    in_last = done[(done["下單時間"] >= last_s) & (done["下單時間"] < last_e + pd.Timedelta(days=1))]
    norm = in_last["商品明細"].map(lambda s: "；".join(sorted(f"{k}×{q}" for k, q in ITEM_RE.findall(str(s)))))
    qty = in_last["商品明細"].map(lambda s: sum(int(q) for _, q in ITEM_RE.findall(str(s))))
    used_codes = done[(done["優惠代碼"] != "") & (done["下單時間"] >= prev_s)]

    overlap = promos[(promos["開始日"] <= month_end) & (promos["結束日"] >= month_start)]
    fest = {f"{month_start.year}-{k}": v for k, v in rules["proposal"]["festivals"].items()
            if k.startswith(f"{month_start:%m}-")}

    return {
        "提案月份": f"{month_start:%Y-%m}",
        "資料期間": f"{prev_s:%Y-%m-%d} 至 {data_end:%Y-%m-%d}（{last_s:%m} 月只有 {last_days} 天資料，用日均比較）",
        "下月節慶": fest,
        "商品與成本": [{"品號": s, "品名": p["品名"], "類別": p["類別"], "售價": int(p["售價"]),
                    "成本": int(p["成本"]), "備註": "" if pd.isna(p["備註"]) else p["備註"]}
                   for s, p in catalog.iterrows()],
        "銷售趨勢（已完成訂單）": trend,
        f"{last_s:%m}月概況": {
            "完成訂單數": int(len(in_last)), "實付合計": int(in_last["實付金額"].sum()),
            "平均客單價": int(in_last["實付金額"].mean()),
            "每單件數分布": {f"{k} 件": int(v) for k, v in qty.value_counts().sort_index().items()},
        },
        "常見購物籃（上月前 12 名）": [{"內容": k, "筆數": int(v)} for k, v in norm.value_counts().head(12).items()],
        "近兩月優惠碼使用（已完成）": [
            {"代碼": k, "筆數": int(len(g)), "實付合計": int(g["實付金額"].sum())}
            for k, g in used_codes.groupby("優惠代碼")],
        "下月已排定的優惠": [
            {"編號": r["編號"], "名稱": r["優惠名稱"], "類型": r["優惠類型"],
             "期間": f"{r['開始日']:%m/%d}–{r['結束日']:%m/%d}", "內容": r["優惠內容"],
             "代碼": r["代碼／前綴"], "審核狀態": r["審核狀態"], "備註": "" if pd.isna(r["備註"]) else r["備註"]}
            for r in overlap.to_dict("records")],
        "已退回不得再提": [{"名稱": r["優惠名稱"], "內容": r["優惠內容"], "原因": r["備註"]}
                      for r in promos[promos["審核狀態"] == "退回"].to_dict("records")],
        "_history_codes": sorted((set(promos["代碼／前綴"]) | set(orders["優惠代碼"])) - {""}),
        "_promos": promos, "_products": products, "_catalog": catalog,
        "_month_start": month_start, "_month_end": month_end,
    }


# ============================================================
# 2. 請 Gemini 發想（R01、R03）
# ============================================================

def build_prompt(ctx: dict, rules: dict, platforms: list[str]) -> str:
    pr, cr = rules["proposal"], rules["coupon"]
    facts = {k: v for k, v in ctx.items() if not k.startswith("_")}
    return f"""你是 lumi（保養品＋美容課程電商）的資深行銷企劃。請依下方「資料」為 {ctx['提案月份']} 發想 {pr['min_count']}–{pr['max_count']} 個活動提案，交給主管挑選。

## 發想依據（必須用資料說話）
- 下月節慶、上月熱銷／滯銷、哪幾堂課程較少人約；每案的「發想依據」要引用資料中的具體數字。
- 下月已排定的優惠會和新提案疊加：盡量錯開時段，或在發想依據中說明如何搭配。
- 「已退回不得再提」的內容不可再提出相同或換湯不換藥的優惠。
- 毛利不能賠錢；最怕多個優惠疊加。折扣力道要保守（系統會再算最慘疊加毛利，紅燈會退回給你改）。
- 購買組合中的限期商品必須在活動全期可下單，確認商品備註的截止日。
- 上月每單 2 件以下占多數，可思考如何拉高件數或客單價。

## 規則
- 優惠類型只能是：{"、".join(pr['allowed_types'])}。
- 只有「活動碼」需要結帳輸入代碼，要填「代碼關鍵字」：中文或半形英數、無空格，系統會自動加上「{cr['prefix']}」開頭，不可與歷史代碼重複（歷史代碼：{"、".join(ctx['_history_codes'])}）。其他類型「代碼關鍵字」留空字串。
- 「優惠內容」寫法（系統要解析，請照格式）：
  - 活動碼：「結帳輸入代碼，滿 $2,000 折 $250」或「結帳輸入代碼 9 折」
  - 滿額折：「滿 $2,000 折 $200」
  - 全館折扣：「任 2 件 9 折」或「任 2 件折 $150」
  - 課程折扣：「課程類商品 85 折」
  - 組合價：用文字描述，並另外填「組合價內容」與「組合價」
  - 贈品：用文字描述，並另外填「贈品」與「贈品門檻」（贈品成本會算進毛利）
- 開始日、結束日在 {ctx['提案月份']} 內，格式 YYYY-MM-DD。
- 投放平台從這些選：{"、".join(platforms)}（可多選）。投短影音的活動之後要做 15–30 秒直式影片。
- 排版色系參考：主色、輔色、版面配置、字體感覺，讓設計師能直接開工。
- 模特參考：要用 AI 生成的虛擬模特（不用網路圖），描述年齡層、外型、妝髮、服裝、場景、光線；同一檔的方圖、直圖、影片會用同一人。
- 購買組合：剛好 3 種「常見」購買組合，優先參考常見購物籃，且每一種都要符合本案優惠的使用條件（達門檻、含組合品項等）。品號只能用商品與成本表裡的品號。

## 輸出
只輸出 JSON，不要其他文字：
{{"提案": [{{
  "活動名稱": "", "優惠類型": "", "開始日": "YYYY-MM-DD", "結束日": "YYYY-MM-DD", "對象": "全會員",
  "優惠內容": "", "門檻": "單筆滿 $2000 或 —", "代碼關鍵字": "",
  "投放平台": ["社群"], "主標": "15 字內", "副標": "20 字內",
  "排版色系參考": "", "模特參考": "", "發想依據": "",
  "組合價內容": [{{"品號": "C21", "數量": 1}}], "組合價": 0,
  "贈品": [{{"品號": "P09", "數量": 1}}], "贈品門檻": 0,
  "購買組合": [{{"名稱": "", "品項": [{{"品號": "P03", "數量": 1}}]}}]
}}]}}
（非組合價：「組合價內容」為空陣列、「組合價」為 0；非贈品：「贈品」為空陣列、「贈品門檻」為 0）

## 資料
{chr(10).join(f"### {k}{chr(10)}{json.dumps(v, ensure_ascii=False, default=str)}" for k, v in facts.items())}
"""


def load_api_key() -> str | None:
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    env = ROOT / ".env"
    if not key and env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            k, _, v = line.partition("=")
            if k.strip() in ("GEMINI_API_KEY", "GOOGLE_API_KEY") and v.strip():
                key = v.strip().strip('"').strip("'")
    return key


class GeminiChat:
    """保留對話紀錄，讓「錯誤回饋 → 修正」可以接續上一輪。"""

    def __init__(self, model: str):
        from google import genai  # 只有真的呼叫 API 時才需要這個套件
        from google.genai import types
        key = load_api_key()
        if not key:
            raise SystemExit("找不到 Gemini API 金鑰：請設定環境變數 GEMINI_API_KEY，或在專案根目錄建立 .env 寫入 GEMINI_API_KEY=你的金鑰")
        self.client, self.types, self.model, self.history = genai.Client(api_key=key), types, model, []

    def ask(self, text: str) -> str:
        t = self.types
        from google.genai import errors
        self.history.append(t.Content(role="user", parts=[t.Part(text=text)]))
        waits = [15, 30, 60]
        for n in range(len(waits) + 1):
            try:
                resp = self.client.models.generate_content(
                    model=self.model, contents=self.history,
                    config=t.GenerateContentConfig(response_mime_type="application/json", temperature=0.9))
                break
            except errors.APIError as e:
                if e.code == 404:
                    raise SystemExit(f"模型「{self.model}」不存在或已停用，請改 config/rules.toml 的 model。Google 回覆：{e.message}")
                if e.code not in (429, 500, 503) or n == len(waits):
                    raise SystemExit(f"Gemini 呼叫失敗（{e.code}）：{e.message}")
                print(f"  Gemini 暫時無法回應（{e.code}），{waits[n]} 秒後重試…")
                time.sleep(waits[n])
        self.history.append(t.Content(role="model", parts=[t.Part(text=resp.text)]))
        return resp.text


def parse_json(text: str) -> list[dict]:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    data = json.loads(text)
    return data["提案"] if isinstance(data, dict) else data


# ============================================================
# 3. 程式算毛利（R04、R06、R07）
# ============================================================

class Pricer:
    """把購物籃逐步套上組合價、贈品、自動折扣、優惠碼、購物金、KOC 分潤，算出毛利。"""

    def __init__(self, catalog: pd.DataFrame):
        self.cat = catalog

    def line(self, sku: str, qty: int) -> dict:
        p = self.cat.loc[sku]
        return dict(sku=sku, cat=p["類別"], qty=qty, list=float(p["售價"] * qty),
                    paid=float(p["售價"] * qty), cost=float(p["成本"] * qty))

    def name(self, items: list[tuple[str, int]]) -> str:
        return "＋".join(f"{self.cat.at[s, '品名']}×{q}" for s, q in items)

    @staticmethod
    def apply_rule(lines: list[dict], rule: dict) -> bool:
        elig = [l for l in lines if rule["scope"] == "全館" or l["cat"] == rule["scope"]]
        if not elig or sum(l["qty"] for l in elig) < rule["min_qty"] or sum(l["list"] for l in elig) < rule["threshold"]:
            return False
        if rule["kind"] == "percent":
            for l in elig:
                l["paid"] *= rule["value"]
        else:
            total = sum(l["paid"] for l in elig)
            off = min(rule["value"], total)
            for l in elig:
                l["paid"] -= off * l["paid"] / total if total else 0
        return True

    def apply_bundle(self, lines: list[dict], bundle: dict[str, int], price: float) -> tuple[list[dict], bool]:
        have = {}
        for l in lines:
            have[l["sku"]] = have.get(l["sku"], 0) + l["qty"]
        n = min(have.get(s, 0) // q for s, q in bundle.items())
        if n == 0:
            return lines, False
        out = []
        for l in lines:
            rest = l["qty"] - bundle.get(l["sku"], 0) * n
            if l["sku"] not in bundle:
                out.append(l)
            elif rest > 0:
                out.append(self.line(l["sku"], rest))
        cats = {self.cat.at[s, "類別"] for s in bundle}
        out.append(dict(sku="本案組合", cat=cats.pop() if len(cats) == 1 else "組合",
                        qty=sum(bundle.values()) * n,
                        list=float(sum(self.cat.at[s, "售價"] * q for s, q in bundle.items()) * n),
                        paid=float(price * n),
                        cost=float(sum(self.cat.at[s, "成本"] * q for s, q in bundle.items()) * n)))
        return out, True

    def run(self, items, prop: dict, autos=(), code=None, credit=0.0) -> dict:
        """prop：本案；autos：同時有效的其他自動折扣；code：這一單用的碼（dict(名稱, rule, commission)）。"""
        lines = [self.line(s, q) for s, q in items]
        listed = sum(l["list"] for l in lines)
        effective, used = False, []
        if prop["kind"] == "bundle":
            lines, effective = self.apply_bundle(lines, prop["bundle"], prop["bundle_price"])
        elif prop["kind"] == "gift":
            if listed >= prop["gift_threshold"]:
                effective = True
                lines += [dict(self.line(s, q), qty=0, list=0.0, paid=0.0) for s, q in prop["gift"].items()]
        elif not prop["is_code"]:
            effective = self.apply_rule(lines, prop["rule"])
        for a in autos:
            if self.apply_rule(lines, a["rule"]):
                used.append(a["名稱"])
        commission = 0.0
        if code is not None:
            if self.apply_rule(lines, code["rule"]):
                if code is prop:
                    effective = True
                else:
                    used.append(code["名稱"])
                commission = code.get("commission", 0.0)
        paid = sum(l["paid"] for l in lines)
        cr = min(credit, paid)
        paid -= cr
        comm = paid * commission
        cost = sum(l["cost"] for l in lines)
        profit = paid - cost - comm
        return dict(effective=effective, listed=listed, paid=paid, cost=cost, profit=profit,
                    rate=profit / paid if paid > 0 else -1.0, used=used, credit=cr, commission=comm)


def prop_rule(p: dict, cr: dict) -> dict:
    """把 AI 的提案轉成可計算的規則；解析不了回傳 None。"""
    t = p["優惠類型"]
    if t == "組合價":
        return dict(kind="bundle", is_code=False, bundle={i["品號"]: int(i["數量"]) for i in p.get("組合價內容") or []},
                    bundle_price=float(p.get("組合價") or 0))
    if t == "贈品":
        return dict(kind="gift", is_code=False, gift={i["品號"]: int(i["數量"]) for i in p.get("贈品") or []},
                    gift_threshold=float(p.get("贈品門檻") or 0))
    rule = parse_discount(p["優惠內容"], t)
    if rule is None:
        return None
    return dict(kind=rule["kind"], is_code=t in cr["code_types"], rule=rule, 名稱=p["活動名稱"])


def existing_codes(promos: pd.DataFrame, rules: dict, start, end) -> list[dict]:
    """期間內已核准、需輸入的碼（一單最多用一組，R07）。"""
    cr = rules["coupon"]
    m = promos[(promos["審核狀態"] == "審核通過") & (promos["優惠類型"].isin(cr["code_types"]))
               & (promos["開始日"] <= end) & (promos["結束日"] >= start)]
    out = []
    for r in m.to_dict("records"):
        rule = parse_discount(r["優惠內容"], r["優惠類型"])
        if rule:
            out.append({"名稱": f"{r['優惠名稱']}（{r['代碼／前綴']}）", "rule": rule,
                        "開始日": r["開始日"], "結束日": r["結束日"],
                        "commission": rules["koc"]["commission_rate"] if r["優惠類型"] == "KOC 碼" else 0.0})
    return out


def worst_for(pricer: Pricer, baskets, prop, start, end, autos, codes, credit, stack=True) -> dict | None:
    """在活動期間每一天、每個購物籃、每一組可能的碼之中，找毛利率最低的情境。"""
    worst = None
    for day in pd.date_range(start, end, freq="D"):
        autos_today = [a for a in autos if a["開始日"] <= day <= a["結束日"]] if stack else []
        if prop["is_code"]:
            code_opts = [prop]
        else:
            code_opts = [None] + ([c for c in codes if c["開始日"] <= day <= c["結束日"]] if stack else [])
        for items in baskets:
            for code in code_opts:
                r = pricer.run(items, prop, autos_today, code, credit)
                if r["effective"] and (worst is None or r["rate"] < worst["rate"]):
                    worst = dict(r, day=day, items=items)
    if worst:
        w = worst
        worst["說明"] = (f"{w['day']:%m/%d} 買 {pricer.name(w['items'])}（原價 ${w['listed']:,.0f}）"
                       + (f"，疊加 {'、'.join(w['used'])}" if w["used"] else "")
                       + "＋本案" + (f"＋購物金 ${w['credit']:,.0f}" if w["credit"] else "")
                       + (f"，扣 KOC 分潤 ${w['commission']:,.0f}" if w["commission"] else ""))
    return worst


def light_of(rate: float, mr: dict) -> str:
    return "紅燈" if rate < mr["red"] else ("黃燈" if rate < mr["green"] else "綠燈")


# ============================================================
# 4. 檢核 + 試算
# ============================================================

def evaluate(props: list[dict], ctx: dict, rules: dict, platforms: list[str]) -> tuple[list[dict], list[str]]:
    """回傳（試算後的提案, 要丟回給 AI 修正的錯誤）。"""
    pr, cr, mr = rules["proposal"], rules["coupon"], rules["margin"]
    catalog, promos = ctx["_catalog"], ctx["_promos"]
    sellable = set(catalog[catalog["售價"] > 0].index)
    pricer = Pricer(catalog)
    pattern = re.compile(cr["pattern"])
    history = set(ctx["_history_codes"])
    returned = [parse_discount(r["內容"]) for r in ctx["已退回不得再提"]]
    errors, results, codes_now = [], [], set()

    if not pr["min_count"] <= len(props) <= pr["max_count"]:
        errors.append(f"提案數量是 {len(props)} 個，需要 {pr['min_count']}–{pr['max_count']} 個（R01）")

    for i, p in enumerate(props, 1):
        tag = f"第 {i} 案「{p.get('活動名稱', '')}」"
        err = []
        for f in ["活動名稱", "優惠類型", "開始日", "結束日", "對象", "優惠內容", "主標", "副標", "排版色系參考", "模特參考", "發想依據"]:
            if not str(p.get(f, "")).strip():
                err.append(f"缺少「{f}」（R03）")
        if p.get("優惠類型") not in pr["allowed_types"]:
            err.append(f"優惠類型「{p.get('優惠類型')}」不在允許清單 {pr['allowed_types']}")
        try:
            start, end = pd.Timestamp(p["開始日"]), pd.Timestamp(p["結束日"])
            if not (ctx["_month_start"] <= start <= end <= ctx["_month_end"]):
                err.append(f"日期 {p['開始日']}–{p['結束日']} 不在 {ctx['提案月份']} 內或開始晚於結束")
        except Exception:
            err.append("開始日／結束日不是 YYYY-MM-DD")
            start = end = None
        plats = p.get("投放平台") or []
        plats = [plats] if isinstance(plats, str) else plats
        if not plats or set(plats) - set(platforms):
            err.append(f"投放平台需從 {platforms} 選，目前是 {plats}")

        if p.get("優惠類型") in cr["code_types"]:
            kw = re.sub(r"\s+", "", str(p.get("代碼關鍵字", "")))
            code = cr["prefix"] + kw
            if not kw or not pattern.match(code):
                err.append(f"代碼關鍵字「{kw}」格式不符：只能中文或半形英數（R12）")
            elif code in history or code in codes_now:
                err.append(f"代碼「{code}」與歷史碼或本批重複，請換關鍵字（R14）")
            codes_now.add(code)
        else:
            p["代碼關鍵字"] = ""

        rule = prop_rule(p, cr) if p.get("優惠類型") in pr["allowed_types"] else None
        if p.get("優惠類型") in pr["allowed_types"] and rule is None:
            err.append(f"優惠內容「{p.get('優惠內容')}」系統無法解析，請照規定寫法")
        if rule and rule["kind"] == "bundle":
            if not rule["bundle"] or set(rule["bundle"]) - sellable:
                err.append("組合價內容的品號不存在")
            elif not 0 < rule["bundle_price"] < sum(catalog.at[s, "售價"] * q for s, q in rule["bundle"].items()):
                err.append("組合價需大於 0 且低於原價合計")
        if rule and rule["kind"] == "gift":
            if not rule["gift"] or set(rule["gift"]) - set(catalog.index):
                err.append("贈品品號不存在")
            if rule["gift_threshold"] <= 0:
                err.append("贈品門檻需大於 0")
        if rule and "rule" in rule and any(
                r and r["kind"] == rule["rule"]["kind"] and r["value"] == rule["rule"]["value"]
                and r["threshold"] == rule["rule"]["threshold"] for r in returned):
            err.append("與已退回的優惠內容相同，不得再提（R05）")

        sell_until = mr.get("sell_until", {})
        expired = {sku for sku, last_day in sell_until.items()
                   if end is not None and end > pd.Timestamp(last_day)}
        if rule and rule["kind"] == "bundle" and set(rule["bundle"]) & expired:
            err.append("組合價品項無法在活動全期下單")

        baskets = []
        combos = p.get("購買組合") or []
        if len(combos) != 3:
            err.append(f"購買組合需要剛好 3 種，目前 {len(combos)} 種（R04）")
        for c in combos:
            items = [(it["品號"], int(it["數量"])) for it in c.get("品項", [])]
            if not items or {s for s, _ in items} - sellable or any(not 1 <= q <= 10 for _, q in items):
                err.append(f"購買組合「{c.get('名稱')}」品號不存在或數量不合理")
                items = None
            elif {s for s, _ in items} & expired:
                err.append(f"購買組合「{c.get('名稱')}」含活動期間停售的商品")
            baskets.append(items)

        if err or start is None:
            errors += [f"{tag}：{e}" for e in err]
            continue

        # ---- 毛利試算 ----
        autos, unparsed = auto_discounts(promos, cr["auto_types"], start, end)
        codes = existing_codes(promos, rules, start, end)
        credit = mr["store_credit"]
        combo_out, notes = [], []
        for c, items in zip(combos, baskets):
            alone = pricer.run(items, rule, code=rule if rule["is_code"] else None)
            if not alone["effective"]:
                notes.append(f"組合「{c.get('名稱')}」用不到本案優惠，請換組合")
                errors.append(f"{tag}：購買組合「{c.get('名稱')}」（{pricer.name(items)}，原價 ${alone['listed']:,.0f}）不符合本案使用條件（R04 要算會用到本案優惠的組合）")
            w = worst_for(pricer, [items], rule, start, end, autos, codes, credit)
            combo_out.append(dict(名稱=c.get("名稱", ""), 內容=pricer.name(items), alone=alone, worst=w))

        # 最慘情境除了 3 個組合，也掃單品 1～N 件與組合價本身（R06）
        scan = [b for b in baskets if b] + [[(s, q)] for s in sorted(sellable - expired) for q in range(1, mr["max_qty"] + 1)]
        if rule["kind"] == "bundle":
            scan += [list({s: q * k for s, q in rule["bundle"].items()}.items()) for k in (1, 2)]
        stacked = worst_for(pricer, scan, rule, start, end, autos, codes, credit, stack=True)
        if rule["is_code"]:  # 碼可以設成不可併用（R16），燈號看不併用的最慘
            base = worst_for(pricer, scan, rule, start, end, autos, codes, credit, stack=False)
        else:                # 自動折扣擋不住別人的碼，燈號看併用的最慘
            base = stacked
        light = light_of(base["rate"], mr) if base else "無法試算"
        if light == "紅燈":
            errors.append(f"{tag}：最慘情境毛利率 {base['rate']:.0%}（{base['說明']}），會賠錢，請降低折扣或改設計（R06）")

        if light == "黃燈":
            notes.append(f"最慘毛利 {base['rate']:.0%} 低於 {mr['green']:.0%}，需主管確認")
        if rule["is_code"] and stacked and stacked["rate"] < mr["green"]:
            notes.append(f"與自動折扣併用最慘只剩 {stacked['rate']:.0%}，產碼時會設為不可併用（R16）")
        if unparsed:
            notes.append("未納入試算的自動折扣：" + "、".join(unparsed))
        results.append(dict(p=p, plats=plats, rule=rule, combos=combo_out, stacked=stacked, base=base,
                            light=light, notes=notes, start=start, end=end))

    # 本批提案彼此時間重疊 → 若都核准會疊加，提醒主管（R07）
    for a in results:
        for b in results:
            if a is not b and a["start"] <= b["end"] and b["start"] <= a["end"]:
                a["notes"].append(f"與「{b['p']['活動名稱']}」時間重疊，若同時核准會疊加")
    return results, errors


def pct(x) -> str:
    return "" if x is None else f"{x:.1%}"


def to_rows(results: list[dict], month_start: pd.Timestamp, mr: dict) -> pd.DataFrame:
    rows = []
    for n, r in enumerate(results, 1):
        p = r["p"]
        row = {
            "提案編號": f"D{month_start:%y%m}{n:02d}", "活動名稱": p["活動名稱"], "優惠類型": p["優惠類型"],
            "開始日": f"{r['start']:%Y-%m-%d}", "結束日": f"{r['end']:%Y-%m-%d}", "對象": p["對象"],
            "優惠內容": p["優惠內容"], "門檻": p.get("門檻") or "—", "代碼關鍵字": p["代碼關鍵字"],
            "投放平台": ";".join(r["plats"]), "主標": p["主標"], "副標": p["副標"],
            "審核狀態": "草稿", "主管意見": "",
            "排版色系參考": p["排版色系參考"], "模特參考": p["模特參考"], "發想依據": p["發想依據"],
        }
        summary = []
        for k, c in enumerate(r["combos"], 1):
            a, w = c["alone"], c["worst"]
            row.update({
                f"組合{k}": f"{c['名稱']}：{c['內容']}", f"組合{k}_原價": round(a["listed"]),
                f"組合{k}_實付": round(a["paid"]), f"組合{k}_成本": round(a["cost"]),
                f"組合{k}_毛利": round(a["profit"]), f"組合{k}_毛利率": pct(a["rate"]),
                f"組合{k}_最慘疊加毛利率": pct(w["rate"]) if w else "",
            })
            summary.append(f"{c['名稱']} 實付 ${a['paid']:,.0f}／毛利 ${a['profit']:,.0f}（{a['rate']:.0%}）")
        b, s = r["base"], r["stacked"]
        row.update({
            "毛利試算": "；".join(summary) + f"；最慘 {b['rate']:.0%}（{r['light']}）",
            "最慘毛利率": pct(b["rate"]), "最慘情境": b["說明"],
            "併用自動折扣最慘毛利率": pct(s["rate"]) if s else "",
            "毛利燈號": r["light"], "系統檢核": "；".join(dict.fromkeys(r["notes"])),
        })
        rows.append(row)
    return pd.DataFrame(rows)


# ============================================================
# 主程式
# ============================================================

def main():
    ap = argparse.ArgumentParser(description="用 Gemini 產生下月活動提案，並由程式試算毛利")
    ap.add_argument("--month", default="2026-12", help="提案月份 YYYY-MM")
    ap.add_argument("--out", help="輸出 CSV（預設 data/提案_<月份>_AI草稿.csv）")
    ap.add_argument("--from-json", help="不呼叫 API，改讀之前存下的 Gemini 回應")
    ap.add_argument("--prompt-only", action="store_true", help="只輸出要給 Gemini 的提示詞，不呼叫 API")
    args = ap.parse_args()

    rules = load_config("rules.toml")
    platforms = [v["name"] for v in load_config("platforms.toml").values()]
    month_start = pd.Timestamp(f"{args.month}-01")
    out = Path(args.out) if args.out else ROOT / "data" / f"提案_{args.month}_AI草稿.csv"
    out = out if out.is_absolute() else ROOT / out
    raw_path = ROOT / "data" / "AI回應" / f"提案_AI回應_{args.month}.json"  # 放 data/，組員也能重算
    raw_path.parent.mkdir(parents=True, exist_ok=True)

    print(f"整理 {args.month} 提案資料（訂單、成本、優惠規劃表）…")
    ctx = build_context(month_start, rules)
    prompt = build_prompt(ctx, rules, platforms)
    if args.prompt_only:
        p = OUT / f"提案_提示詞_{args.month}.txt"
        p.write_text(prompt, encoding="utf-8")
        print(f"已輸出提示詞：{p}")
        return

    if args.from_json:
        src = Path(args.from_json)
        src = src if src.is_absolute() else ROOT / src
        props = parse_json(src.read_text(encoding="utf-8"))
        results, errors = evaluate(props, ctx, rules, platforms)
    else:
        model = os.environ.get("GEMINI_MODEL") or rules["proposal"]["model"]
        chat = GeminiChat(model)
        print(f"請 Gemini（{model}）發想提案…")
        text = chat.ask(prompt)
        for attempt in range(rules["proposal"]["max_retries"] + 1):
            try:
                props = parse_json(text)
                results, errors = evaluate(props, ctx, rules, platforms)
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
                props, results, errors = [], [], [f"回應不是規定的 JSON 格式：{e}"]
            raw_path.write_text(text, encoding="utf-8")
            if not errors or attempt == rules["proposal"]["max_retries"]:
                break
            print(f"  第 {attempt + 1} 輪有 {len(errors)} 個問題，請 Gemini 修正：")
            for e in errors:
                print(f"   - {e}")
            text = chat.ask("系統檢核發現以下問題，請修正後輸出完整的 JSON（全部提案，不只改有問題的）：\n"
                            + "\n".join(f"- {e}" for e in errors))

    if not results:
        raise SystemExit("沒有可用的提案：\n" + "\n".join(errors))
    df = to_rows(results, month_start, rules["margin"])
    df.to_csv(out, index=False, encoding="utf-8-sig")

    print(f"\n=== {args.month} 活動提案（{len(df)} 案，皆為草稿）===")
    for r in df.to_dict("records"):
        print(f"\n{r['提案編號']} {r['活動名稱']}｜{r['優惠類型']}｜{r['開始日']}–{r['結束日']}｜{r['毛利燈號']}")
        print(f"  {r['優惠內容']}　主標：{r['主標']}／{r['副標']}")
        for k in (1, 2, 3):
            print(f"  組合{k} {r[f'組合{k}']}：實付 ${r[f'組合{k}_實付']:,}、毛利率 {r[f'組合{k}_毛利率']}（最慘疊加 {r[f'組合{k}_最慘疊加毛利率']}）")
        print(f"  最慘：{r['最慘毛利率']}　{r['最慘情境']}")
        if r["系統檢核"]:
            print(f"  檢核：{r['系統檢核']}")
    if errors:
        print("\n⚠ 重試後仍未解決的問題（相關提案已排除或需人工修改）：")
        for e in errors:
            print(f"  - {e}")
    print(f"\n已輸出：{out}")
    if not args.from_json:
        print(f"        {raw_path}（Gemini 原始回應，可用 --from-json 重算）")
    shown = out.relative_to(ROOT).as_posix() if out.is_relative_to(ROOT) else str(out)
    print("下一步：行銷挑選修改 → 審核狀態改「待審」→ 主管核准改「審核通過」→ "
          f'python src/coupon_gen.py --proposals "{shown}"')


if __name__ == "__main__":
    main()
