"""文案與素材產生器（R20–R25）。

只處理「審核通過」的提案（R08）。分兩步：

1) 文案、短影音腳本、生圖提示詞（Gemini 寫字、程式檢核）
    python src/creative_gen.py copy --month 2026-12

2) 方圖 1:1、限動直圖 9:16（程式裁圖＋疊字，碼與主副標不交給 AI 畫，避免寫錯字）
    python src/creative_gen.py compose --month 2026-12

    圖片來源：依「生圖提示詞」在 AI Studio／Google Flow 生成後，存成
        outputs/素材_2026-12/原圖/D261202_v1_方圖.png、D261202_v1_直圖.png
    （檔名中間是活動主檔的「核准版本」；沒版本號的舊原圖仍可讀）
    （jpg 也可以）。還沒放圖時會用提案主色當底，先看版型。

產出（outputs/素材_2026-12/）：
- 文案_2026-12.xlsx         各平台文案（行銷改這份）
- 生圖提示詞_2026-12.md     每檔：模特參考圖 → 方圖 → 直圖，同一位模特（R23）
- 腳本_D2612xx.md           投短影音的活動先出腳本（R24），行銷改完把「狀態：待確認」改成「狀態：已確認」才做影片
- 成品/D2612xx_v1_方圖.png、D2612xx_v1_直圖.png、D2612xx_v1_短影音.mp4（檔名含核准版本，R05）
- 成品/舊版/                  改版後的舊版素材搬到這裡，不刪、不覆蓋，不可再用
"""
from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path

import pandas as pd
from PIL import Image, ImageDraw, ImageFont

from common import OUT, ROOT, load_config
from master_sheet import sync_master
from proposal_gen import GeminiChat

PLATFORM_ITEMS = {
    "社群": "貼文（150 字內，含 3–5 個 hashtag）",
    "搜尋": "標題×3（各 15 字內）、說明×2（各 45 字內）",
    "短影音": "影片說明（60 字內，含 hashtag）",
    "通訊軟體": "推播訊息（60 字內）",
    "聯播網": "橫幅標語（20 字內）、說明（40 字內）",
}
# 這些項目太短放不下碼，其他項目一定要寫出碼（R22）
SHORT_ITEMS = ("標題", "標語")
FONT_DIR = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"


def load_approved(path: Path, month: str, master_file: str | None = None) -> tuple[pd.DataFrame, list[str]]:
    props = pd.read_csv(path, encoding="utf-8-sig", dtype=str).fillna("")
    props = sync_master(props, master_file)
    skipped =[f"{r['提案編號']} {r['活動名稱']}：審核狀態「{r['審核狀態']}」，未核准不做素材（R08）"
               for r in props.to_dict("records") if r["審核狀態"] != "審核通過"]
    approved = props[props["審核狀態"] == "審核通過"].copy()
    # 優惠碼以產碼結果為準，需輸入碼的提案必須先通過產碼檢核。
    codes = {}
    xlsx = OUT / f"優惠碼設定_{month}.xlsx"
    if xlsx.exists():
        df = pd.read_excel(xlsx, sheet_name="優惠碼設定", dtype=str)
        codes = dict(zip(df["提案"], df["優惠碼"]))
    code_types = load_config("rules.toml")["coupon"]["code_types"]
    needs_code = approved["優惠類型"].isin(code_types)
    approved["優惠碼"] = approved["提案編號"].map(codes).where(needs_code).fillna("")
    blocked = needs_code & approved["優惠碼"].eq("")
    skipped.extend(f"{r.提案編號} {r.活動名稱}：缺少通過檢核的優惠碼，請先執行產碼"
                   for r in approved[blocked].itertuples())
    return approved[~blocked], skipped


def apply_versions(approved: pd.DataFrame, overrides: str | None) -> pd.DataFrame:
    """R05：素材綁定活動主檔的「核准版本」。

    來源優先順序：--versions D261203=v2 → 活動主檔的「核准版本」欄（sync_master 已帶入；\n    沒設定主檔時才是提案 CSV 的欄位）→ v1
    （主檔規則：第一次送審版本空白即為 v1，退回再送才會 +1）。
    """
    approved = approved.copy()
    col = approved["核准版本"] if "核准版本" in approved else pd.Series("", index=approved.index)
    approved["核准版本"] = col.fillna("").astype(str).str.strip().str.lower()
    for item in filter(None, (overrides or "").split(",")):
        pid, _, ver = item.partition("=")
        approved.loc[approved["提案編號"] == pid.strip(), "核准版本"] = ver.strip().lower()
    blank = approved["核准版本"].eq("")
    if blank.any():
        print("提醒：" + "、".join(approved.loc[blank, "提案編號"]) + " 沒有核准版本，視為 v1")
        approved.loc[blank, "核准版本"] = "v1"
    bad = ~approved["核准版本"].str.fullmatch(r"v\d+")
    if bad.any():
        raise SystemExit("核准版本格式要像 v1、v2：" + "、".join(
            f"{r.提案編號}={r.核准版本}" for r in approved[bad].itertuples()))
    return approved


def tag(r: dict) -> str:
    """素材檔名前綴：提案編號_核准版本，例如 D261203_v1。"""
    return f"{r['提案編號']}_{r['核准版本']}"


VERSIONED = re.compile(r"^(D\d+)_(v\d+)_")


def archive_old(dst: Path, r: dict) -> list[str]:
    """把同一檔、不是目前核准版本的成品搬到 成品/舊版/，不刪、不覆蓋。

    沒有版本號的舊檔名（D261203_方圖.png）展示網頁還在讀，先留在原處。
    """
    moved = []
    old = dst / "舊版"
    for p in sorted(dst.glob(f"{r['提案編號']}_v*_*")):
        m = VERSIONED.match(p.name)
        if not p.is_file() or not m or m[2] == r["核准版本"]:
            continue
        old.mkdir(exist_ok=True)
        target, n = old / p.name, 2
        while target.exists():  # 舊版資料夾已有同名檔：加序號，不覆蓋
            target = old / f"{p.stem}_{n}{p.suffix}"
            n += 1
        p.rename(target)
        moved.append(f"{p.name} → 舊版/{target.name}")
    for m in moved:
        print(f"  已作廢：{m}")
    return moved


# ============================================================
# 1. 文案、腳本、生圖提示詞
# ============================================================

def build_prompt(approved: pd.DataFrame) -> str:
    items = []
    for r in approved.to_dict("records"):
        plats = [p for p in r["投放平台"].split(";") if p]
        items.append({k: r[k] for k in ["提案編號", "活動名稱", "優惠類型", "開始日", "結束日", "對象", "優惠內容",
                                        "門檻", "主標", "副標", "排版色系參考", "模特參考"]}
                     | {"優惠碼": r["優惠碼"] or "（不需輸入代碼）", "投放平台": plats,
                        "要寫的文案": {p: PLATFORM_ITEMS[p] for p in plats if p in PLATFORM_ITEMS},
                        "需要短影音腳本": "短影音" in plats})
    return f"""你是 lumi（保養品＋美容課程電商）的資深文案與視覺企劃。以下是主管已核准的活動，請產出文案與素材所需的文字。

## 規則
- 主標、副標、優惠內容、日期照提案，不可自己改優惠或加碼（R20）。
- 有「優惠碼」的活動，碼要原封不動寫出來（例如「結帳輸入 lumi跨年」）：社群貼文、推播訊息、影片說明、聯播網說明、短影音字幕都要出現；搜尋標題與橫幅標語太短可以不放（R22）。
- 生圖提示詞用英文，給 Gemini 生圖模型用：
  - 「模特參考圖提示詞」：依提案的模特參考，產生一張半身人像，作為同一檔所有素材的同一位模特（R23）。必須是 AI 生成的虛擬人物，不得模仿真實名人。
  - 「方圖提示詞」「直圖提示詞」：開頭寫 "Using the same woman from the reference image"，描述場景、動作、商品（瓶罐不要出現品牌字）、光線、色調（照排版色系參考）。
  - 三個提示詞都要寫 "no text, no letters, no logos"，並留空間：方圖下方 40%、直圖下方 35% 保持簡潔，臉放在畫面上半部（程式之後會在下方疊上標題與優惠碼）。
  - 色調用文字描述（例如 deep midnight navy blue），不要寫色碼（#0B132B），生圖模型會把色碼畫成字。
  - lumi 是台灣品牌：城市場景用台北（例如 Taipei 101、台北夜景），不要用其他城市的地標。
  - 方圖、直圖裡模特要拿本檔活動的商品（無品牌瓶罐）或呈現課程情境；不要出現酒精飲料、酒杯（保養品廣告不宜，平台也會限制）。
  - 短影音的影片生成提示詞同樣遵守以上規則。
- 需要短影音腳本的活動：9:16 直式，總長 15–30 秒，4–6 個分鏡；每個分鏡寫秒數、畫面、旁白、字幕；最後一個分鏡要出現優惠內容（有碼的要出現碼）。另外給每個分鏡一段英文的影片生成提示詞（同一位模特）。

## 輸出
只輸出 JSON：
{{"素材": [{{
  "提案編號": "",
  "文案": [{{"平台": "社群", "項目": "貼文", "內容": ""}}],
  "模特參考圖提示詞": "", "方圖提示詞": "", "直圖提示詞": "",
  "短影音腳本": {{"總秒數": 20, "分鏡": [{{"秒數": "0–3", "畫面": "", "旁白": "", "字幕": "", "影片提示詞": ""}}]}}
}}]}}
（不需要短影音腳本的活動，「短影音腳本」填 null；搜尋的標題×3 請拆成 3 筆，項目寫「標題1」「標題2」「標題3」，說明同理）

## 已核准活動
{json.dumps(items, ensure_ascii=False, indent=1)}
"""


def _seconds(s: str) -> tuple[float, float] | None:
    m = re.findall(r"\d+(?:\.\d+)?", str(s))
    return (float(m[0]), float(m[-1])) if m else None


def check(creatives: list[dict], approved: pd.DataFrame) -> list[str]:
    errors = []
    by_id = {c.get("提案編號"): c for c in creatives}
    for r in approved.to_dict("records"):
        pid, code = r["提案編號"], r["優惠碼"]
        c = by_id.get(pid)
        if not c:
            errors.append(f"{pid}：缺少這檔的素材")
            continue
        plats = [p for p in r["投放平台"].split(";") if p in PLATFORM_ITEMS]
        got = {x.get("平台") for x in c.get("文案", [])}
        for p in plats:
            if p not in got:
                errors.append(f"{pid}：缺少「{p}」文案")
        if code:
            for x in c.get("文案", []):
                if not any(k in x.get("項目", "") for k in SHORT_ITEMS) and code not in x.get("內容", ""):
                    errors.append(f"{pid}：{x.get('平台')}「{x.get('項目')}」沒有寫出優惠碼 {code}（R22）")
        for k in ["模特參考圖提示詞", "方圖提示詞", "直圖提示詞"]:
            if not str(c.get(k, "")).strip():
                errors.append(f"{pid}：缺少「{k}」")
        script = c.get("短影音腳本")
        prompts = [(k, c.get(k, "")) for k in ["模特參考圖提示詞", "方圖提示詞", "直圖提示詞"]] + \
                  [(f"分鏡 {s.get('秒數')} 影片提示詞", s.get("影片提示詞", ""))
                   for s in ((script or {}).get("分鏡") or []) if isinstance(s, dict)]
        for k, p in prompts:  # 程式補的「不拿飲料酒杯」那句不算
            if m := ALCOHOL.search(str(p).replace(NO_DRINK, "")):
                errors.append(f"{pid}：「{k}」出現酒類（{m[0]}），保養品廣告不宜，請改成拿商品或其他道具")
        if "短影音" in plats:
            scenes = (script or {}).get("分鏡") or []
            if not scenes:
                errors.append(f"{pid}：投短影音平台，需要短影音腳本（R24）")
                continue
            end = max((_seconds(s.get("秒數")) or (0, 0))[1] for s in scenes)
            if not 15 <= end <= 30:
                errors.append(f"{pid}：腳本總長 {end:g} 秒，需要 15–30 秒（R24）")
            if code and not any(code in str(s.get("字幕", "")) for s in scenes):
                errors.append(f"{pid}：短影音字幕沒有出現優惠碼 {code}（R22）")
    return errors


def same_sheet(path: Path, sheet: str, table: pd.DataFrame) -> bool:
    """既有 xlsx 的這個分頁，內容（全部當文字比）是否和 table 一樣。"""
    if not path.exists():
        return False
    try:
        old = pd.read_excel(path, sheet_name=sheet, dtype=str).fillna("")
    except Exception:
        return False
    new = table.astype(str).replace({"None": "", "nan": ""})
    return list(old.columns) == list(new.columns) and old.values.tolist() == new.values.tolist()


def write_copy(creatives: list[dict], approved: pd.DataFrame, folder: Path, month: str, force: bool) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    info = {r["提案編號"]: r for r in approved.to_dict("records")}
    rows = []
    for c in creatives:
        r = info.get(c.get("提案編號"))
        if r is None:
            continue
        for x in c.get("文案", []):
            rows.append({"提案": r["提案編號"], "活動": r["活動名稱"], "平台": x.get("平台"), "項目": x.get("項目"),
                         "內容": x.get("內容"), "字數": len(str(x.get("內容", ""))), "主標": r["主標"],
                         "副標": r["副標"], "優惠碼": r["優惠碼"]})
    xlsx = folder / f"文案_{month}.xlsx"
    table = pd.DataFrame(rows)
    if not same_sheet(xlsx, "文案", table):  # 內容一樣就不重寫（xlsx 每次存檔時間不同，會被 git 當成有改）
        with pd.ExcelWriter(xlsx, engine="openpyxl") as w:
            table.to_excel(w, sheet_name="文案", index=False)
            w.sheets["文案"].column_dimensions["E"].width = 80

    md = [f"# {month} 生圖提示詞\n",
          "每一檔依序做三張，**方圖、直圖都要附上第 1 步的模特圖當參考**，才會是同一個人（R23）。\n",
          "建議工具：AI Studio（https://aistudio.google.com）選生圖模型，或 Google Flow。圖上不要有字，字由程式疊上。\n",
          "生好後存到 `outputs/素材_" + month + "/原圖/`，檔名照下方指定（png 或 jpg 都可以），再執行：\n",
          f"```\npython src/creative_gen.py compose --month {month}\n```\n"]
    for c in creatives:
        r = info.get(c.get("提案編號"))
        if r is None:
            continue
        pid, t = r["提案編號"], tag(r)
        md += [f"\n## {pid} {r['活動名稱']}（核准版本 {r['核准版本']}）\n",
               f"色系：{r['排版色系參考']}\n\n模特：{r['模特參考']}\n",
               f"### 1. 模特參考圖 → 存成 `{t}_模特`（比例 3:4）\n```\n{c['模特參考圖提示詞']}\n```\n",
               f"### 2. 方圖 → 存成 `{t}_方圖`（比例 1:1，附上模特參考圖）\n```\n{c['方圖提示詞']}\n```\n",
               f"### 3. 限動直圖 → 存成 `{t}_直圖`（比例 9:16，附上模特參考圖）\n```\n{c['直圖提示詞']}\n```\n"]
    prompts = folder / f"生圖提示詞_{month}.md"
    prompts.write_text("".join(md), encoding="utf-8")
    written = [xlsx, prompts]

    for c in creatives:
        r, script = info.get(c.get("提案編號")), c.get("短影音腳本")
        if r is None or not script:
            continue
        path = folder / f"腳本_{r['提案編號']}.md"
        if path.exists() and read_script(path)[0] == "已確認":
            # R24：行銷改過並確認的腳本是正式版本，--force 也不蓋（AI 初稿重產不出行銷的修改）
            print(f"  {path.name} 行銷已確認，不覆蓋；要重寫請先把檔案裡的「狀態：已確認」改回「待確認」")
            continue
        if path.exists() and not force:
            print(f"  {path.name} 已存在（可能行銷改過），不覆蓋；要重寫請加 --force")
            continue
        lines = [f"# {r['提案編號']} {r['活動名稱']}｜短影音腳本\n",
                 "狀態：待確認\n",
                 "\n> 行銷請直接改這份檔案。改好後把上面那行改成「狀態：已確認」，才會進入影片製作（R24）。\n",
                 f"\n- 規格：9:16 直式，{script.get('總秒數', '')} 秒（15–30 秒）\n- 主標：{r['主標']}\n- 副標：{r['副標']}\n"
                 f"- 優惠：{r['優惠內容']}\n- 優惠碼：{r['優惠碼'] or '不需輸入'}\n- 核准版本：{r['核准版本']}\n- 模特：同生圖提示詞的 {tag(r)}_模特（R23）\n",
                 "\n| 秒數 | 畫面 | 旁白 | 字幕 |\n| --- | --- | --- | --- |\n"]
        for s in script.get("分鏡", []):
            lines.append("| " + " | ".join(str(s.get(k, "")).replace("|", "／").replace("\n", " ")
                                            for k in ["秒數", "畫面", "旁白", "字幕"]) + " |\n")
        lines.append("\n## 各分鏡影片生成提示詞（附上模特參考圖）\n")
        for s in script.get("分鏡", []):
            lines.append(f"\n**{s.get('秒數')}**\n```\n{s.get('影片提示詞', '')}\n```\n")
        path.write_text("".join(lines), encoding="utf-8")
        written.append(path)
    return written


def run_copy(args, approved, folder):
    rules = load_config("rules.toml")
    model = os.environ.get("GEMINI_MODEL") or rules["proposal"]["model"]
    raw = folder / f"素材_AI回應_{args.month}.json"
    if args.from_json:
        creatives = parse_json_any(Path(args.from_json).read_text(encoding="utf-8"))
        errors = check(creatives, approved)
    else:
        chat = GeminiChat(model)
        print(f"請 Gemini（{model}）寫 {len(approved)} 檔的文案、腳本、生圖提示詞…")
        text = chat.ask(build_prompt(approved))
        for attempt in range(rules["proposal"]["max_retries"] + 1):
            try:
                creatives = parse_json_any(text)
                errors = check(creatives, approved)
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
                creatives, errors = [], [f"回應不是規定的 JSON 格式：{e}"]
            folder.mkdir(parents=True, exist_ok=True)
            raw.write_text(text, encoding="utf-8")
            if not errors or attempt == rules["proposal"]["max_retries"]:
                break
            print(f"  第 {attempt + 1} 輪有 {len(errors)} 個問題，請 Gemini 修正：")
            for e in errors:
                print(f"   - {e}")
            text = chat.ask("系統檢核發現以下問題，請修正後輸出完整 JSON（全部活動）：\n" + "\n".join(f"- {e}" for e in errors))
    if not creatives:
        raise SystemExit("沒有可用的素材：\n" + "\n".join(errors))
    files = write_copy(creatives, approved, folder, args.month, args.force)
    print(f"\n=== {args.month} 文案與腳本 ===")
    for f in files:
        print(f"  {f.relative_to(ROOT)}")
    if errors:
        print("\n⚠ 重試後仍未解決，請行銷手動修改：")
        for e in errors:
            print(f"  - {e}")
    print(f"\n下一步：照 {(folder / f'生圖提示詞_{args.month}.md').relative_to(ROOT)} 生圖，存到 "
          f"{(folder / '原圖').relative_to(ROOT)}，再執行 python src/creative_gen.py compose --month {args.month}")


def parse_json_any(text: str) -> list[dict]:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    data = json.loads(text)
    return enforce_image_rules(apply_prompt_overrides(data["素材"] if isinstance(data, dict) else data))


def apply_prompt_overrides(creatives: list[dict]) -> list[dict]:
    """config/rules.toml 的 [creative.prompt_override.<提案編號>]：行銷指定的畫面，取代 Gemini 寫的。"""
    overrides = load_config("rules.toml").get("creative", {}).get("prompt_override", {})
    for c in creatives:
        if isinstance(c, dict):
            for k, v in overrides.get(c.get("提案編號"), {}).items():
                if k in ("模特參考圖提示詞", "方圖提示詞", "直圖提示詞"):
                    c[k] = v
    return creatives


# ---------- 生圖提示詞的固定規則（R23）----------
# Gemini 不一定照提示做，這幾條由程式補上，重新產生也不會掉（以前是產完再手動改 md）
NO_DRINK = "She is not holding any drink or wine glass."
NO_TEXT = "No text, no letters, no logos."
FACE_UP = "Her face in the upper half of the image."
TAIPEI = "The city in the background is Taipei, Taiwan, with Taipei 101 in the skyline."
HEX = re.compile(r"\s*\(?#[0-9A-Fa-f]{6}\)?")  # 色碼會被畫成字，刪掉，只留顏色文字
CITY = re.compile(r"\b(city|cities|skyline|cityscape|downtown|urban|skyscrapers?|fireworks?)\b", re.I)
ALCOHOL = re.compile(r"\b(champagne|wine|cocktails?|beer|alcohol\w*|liquor|toast(?:ing)?)\b", re.I)


def fix_prompt(text: str, face: bool) -> str:
    """刪色碼；缺的固定句補在最後：不拿飲料酒杯、（方圖直圖）臉在上半部、城市場景是台北、不要字。"""
    t = HEX.sub("", str(text or "")).strip()
    if not t:
        return t  # 空的交給 check 報錯，不要補成只有固定句的提示詞
    low = t.lower()
    add = []
    if "not holding any drink" not in low:
        add.append(NO_DRINK)
    if face and "upper half" not in low:
        add.append(FACE_UP)
    if CITY.search(t) and "taipei" not in low:
        add.append(TAIPEI)
    if "no text" not in low:
        add.append(NO_TEXT)
    return " ".join([t.rstrip(), *add]) if add else t


def enforce_image_rules(creatives: list[dict]) -> list[dict]:
    for c in creatives:
        if not isinstance(c, dict):
            continue
        for k, face in (("模特參考圖提示詞", False), ("方圖提示詞", True), ("直圖提示詞", True)):
            if k in c:
                c[k] = fix_prompt(c[k], face)
        for s in ((c.get("短影音腳本") or {}).get("分鏡") or []):
            if isinstance(s, dict) and s.get("影片提示詞"):
                s["影片提示詞"] = fix_prompt(s["影片提示詞"], False)
    return creatives


# ============================================================
# 2. 疊字合成方圖、直圖
# ============================================================

# 中文字型：Windows 微軟正黑體 → Mac 蘋方／黑體 → Linux Noto Sans CJK。
# 都找不到就停止，絕不用不支援中文的預設字型（中文會變方框，還會覆蓋做好的成品）。
CJK_FONTS = {
    True: [FONT_DIR / "msjhbd.ttc", FONT_DIR / "msjh.ttc",
           Path("/System/Library/Fonts/PingFang.ttc"), Path("/System/Library/Fonts/STHeiti Medium.ttc"),
           Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"),
           Path("/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc")],
    False: [FONT_DIR / "msjh.ttc",
            Path("/System/Library/Fonts/PingFang.ttc"), Path("/System/Library/Fonts/STHeiti Light.ttc"),
            Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
            Path("/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc")],
}


def font(bold: bool, size: int) -> ImageFont.FreeTypeFont:
    for p in CJK_FONTS[bold]:
        if p.exists():
            return ImageFont.truetype(str(p), size)
    raise SystemExit("找不到中文字型（微軟正黑體、蘋方或 Noto Sans CJK），為避免中文變方框，"
                     "已停止，成品圖與影片都沒有被覆蓋。")


def check_fonts():
    """疊字前先確認字型，找不到就在寫任何檔案之前停止。"""
    font(True, 24), font(False, 24)
    p = next(p for p in CJK_FONTS[True] if p.exists())
    if p.parent != FONT_DIR:
        print(f"  提醒：這台電腦用 {p.name} 疊字，和原本的微軟正黑體不同；成品會略有差異，"
              "沒有要改素材的話，請不要 commit 成品資料夾的變更。")


def colors(spec: str) -> tuple[tuple, tuple]:
    hexes = re.findall(r"#([0-9A-Fa-f]{6})", spec)
    rgb = [tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) for h in hexes] or [(60, 60, 60)]
    return rgb[0], rgb[1] if len(rgb) > 1 else (255, 255, 255)


def is_light(c) -> bool:
    return 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2] > 160


def wrap(draw, text: str, f, width: int) -> list[str]:
    lines, cur = [], ""
    for ch in text:
        if draw.textlength(cur + ch, font=f) > width and cur:
            lines.append(cur)
            cur = ch
        else:
            cur += ch
    return lines + ([cur] if cur else [])


def find_image(src: Path, r: dict, kind: str, exts=("png", "jpg", "jpeg", "webp")) -> Path | None:
    """原圖先找有版本號的（D261203_v2_方圖），找不到才用沒版本號的舊檔名，並提醒。"""
    for name in (tag(r), r["提案編號"]):
        for ext in exts:
            p = src / f"{name}_{kind}.{ext}"
            if p.exists():
                if name != tag(r) and r["核准版本"] != "v1":
                    print(f"  提醒：{p.name} 沒有版本號，{tag(r)} 沿用這張原圖；畫面要改請另存 {tag(r)}_{kind}")
                return p
    return None


def cover(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    w, h = size
    s = max(w / img.width, h / img.height)
    img = img.resize((round(img.width * s), round(img.height * s)), Image.LANCZOS)
    left, top = (img.width - w) // 2, (img.height - h) // 2
    return img.crop((left, top, left + w, top + h))


def compose_one(r: dict, kind: str, src: Path) -> tuple[Image.Image, bool]:
    size = (1080, 1080) if kind == "方圖" else (1080, 1920)
    W, H = size
    main, accent = colors(r["排版色系參考"])
    path = find_image(src, r, kind)
    if path:
        base = cover(Image.open(path).convert("RGB"), size)
    else:  # 還沒有 AI 圖：主色漸層當底，先看版型
        base = Image.new("RGB", size, main)
        g = ImageDraw.Draw(base)
        for y in range(H):
            t = y / H
            g.line([(0, y), (W, y)], fill=tuple(round(main[i] * (1 - t * 0.35) + accent[i] * t * 0.35) for i in range(3)))
        g.text((W // 2, H * 0.3), f"（待放入 AI 圖：{tag(r)}_{kind}）", font=font(False, 34),
               fill=accent, anchor="mm")
    img = base.convert("RGBA")

    panel_h = round(H * (0.40 if kind == "方圖" else 0.35))
    safe_bottom = 0 if kind == "方圖" else 220          # 限動下方會被回覆框擋住
    top = H - panel_h - safe_bottom
    overlay = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    d.rectangle([0, top, W, H], fill=main + (235,))
    img = Image.alpha_composite(img, overlay)
    d = ImageDraw.Draw(img)
    ink = (34, 34, 34) if is_light(main) else (255, 255, 255)
    pad = 64

    # 品牌字（限動上方避開帳號列）
    d.text((pad, 60 if kind == "方圖" else 250), "lumi", font=font(True, 52), fill=(255, 255, 255),
           stroke_width=2, stroke_fill=(0, 0, 0, 90))

    big = 72 if kind == "方圖" else 84
    y = top + 50
    for line in wrap(d, r["主標"], font(True, big), W - pad * 2):
        d.text((pad, y), line, font=font(True, big), fill=ink)
        y += big + 14
    y += 6
    for line in wrap(d, r["副標"], font(False, 40), W - pad * 2):
        d.text((pad, y), line, font=font(False, 40), fill=ink)
        y += 52
    y += 18
    d.text((pad, y), f"{r['開始日'][5:].replace('-', '/')}–{r['結束日'][5:].replace('-', '/')}",
           font=font(False, 34), fill=ink)

    offer = re.sub(r"^結帳輸入代碼[，,]?\s*", "", r["優惠內容"])
    if r["優惠碼"] or len(offer) > 16:  # 優惠內容放在日期下方（短的、無碼的改做成膠囊）
        y += 52
        for line in wrap(d, offer, font(True, 40), W - pad * 2):
            d.text((pad, y), line, font=font(True, 40), fill=ink)
            y += 52
    if not r["優惠碼"] and len(offer) <= 16:  # 短的優惠另外做成膠囊，跟碼的位置一致
        fo = font(True, 52)
        bw = d.textlength(offer, font=fo) + 80
        bx, by = (W - pad - bw, H - 130) if kind == "方圖" else (pad, y + 90)
        d.rounded_rectangle([bx, by, bx + bw, by + 92], radius=46, fill=accent)
        d.text((bx + 40, by + 46), offer, font=fo, fill=(34, 34, 34) if is_light(accent) else (255, 255, 255), anchor="lm")
    if r["優惠碼"]:  # R22：碼要清楚放在素材上
        label, code = "結帳輸入", r["優惠碼"]
        fl, fc = font(False, 34), font(True, 58)
        bw = d.textlength(label, font=fl) + d.textlength(code, font=fc) + 90
        # 方圖放右下角；直圖緊接在文字下方，避免中間空一大塊
        bx, by = (W - pad - bw, H - 130) if kind == "方圖" else (pad, y + 90)
        d.rounded_rectangle([bx, by, bx + bw, by + 92], radius=46, fill=accent)
        code_ink = (34, 34, 34) if is_light(accent) else (255, 255, 255)
        d.text((bx + 40, by + 46), label, font=fl, fill=code_ink, anchor="lm")
        d.text((bx + 50 + d.textlength(label, font=fl), by + 46), code, font=fc, fill=code_ink, anchor="lm")
    return img.convert("RGB"), path is not None


def run_compose(args, approved, folder):
    check_fonts()
    src, dst = folder / "原圖", folder / "成品"
    src.mkdir(parents=True, exist_ok=True)
    dst.mkdir(parents=True, exist_ok=True)
    print(f"=== {args.month} 方圖／直圖 ===")
    missing = []
    for r in approved.to_dict("records"):
        archive_old(dst, r)
        for kind in ("方圖", "直圖"):
            img, real = compose_one(r, kind, src)
            out = dst / f"{tag(r)}_{kind}.png"
            img.save(out)
            print(f"  {out.relative_to(ROOT)}  {'✓ 已用 AI 圖' if real else '（純色預覽，尚無 AI 圖）'}")
            if not real:
                missing.append(f"{tag(r)}_{kind}")
    if missing:
        print(f"\n還缺的 AI 圖（放進 {src.relative_to(ROOT)}）：" + "、".join(missing))


# ============================================================
# 3. 短影音初稿（R22、R24、R25）：用同一位模特的圖做動態影片，字幕與碼由程式疊上
# ============================================================

VIDEO_W, VIDEO_H, FPS, FADE = 1080, 1920, 30, 0.4


def read_script(path: Path) -> tuple[str, list[dict]]:
    text = path.read_text(encoding="utf-8")
    status = (re.search(r"^狀態：(.+)$", text, re.M) or [None, ""])[1].strip()
    scenes = []
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 4 and (sec := _seconds(cells[0])) and cells[0] != "秒數":
            scenes.append({"start": sec[0], "end": sec[1], "畫面": cells[1], "旁白": cells[2], "字幕": cells[3]})
    return status, scenes


def to_portrait(img: Image.Image) -> Image.Image:
    """轉成 9:16。比例差太多的圖（方圖、3:4）不硬裁：模糊放大當背景，原圖完整放在上方。"""
    img = img.convert("RGB")
    if abs(img.width / img.height - VIDEO_W / VIDEO_H) < 0.05:
        return cover(img, (VIDEO_W, VIDEO_H))
    from PIL import ImageFilter
    bg = cover(img, (VIDEO_W, VIDEO_H)).filter(ImageFilter.GaussianBlur(40))
    bg = Image.blend(bg, Image.new("RGB", bg.size, (0, 0, 0)), 0.35)
    fg = img.resize((VIDEO_W, round(img.height * VIDEO_W / img.width)), Image.LANCZOS)
    if fg.height > VIDEO_H * 0.8:  # 3:4 這類偏高的圖，縮到畫面 80% 高
        fg = img.resize((round(img.width * VIDEO_H * 0.8 / img.height), round(VIDEO_H * 0.8)), Image.LANCZOS)
    bg.paste(fg, ((VIDEO_W - fg.width) // 2, 180))
    return bg


def subtitle_layer(text: str, r: dict) -> Image.Image:
    """字幕條：在限動安全區上方，白字＋深色底；碼用輔色標出來（R22）。"""
    layer = Image.new("RGBA", (VIDEO_W, VIDEO_H), (0, 0, 0, 0))
    if not text:
        return layer
    d = ImageDraw.Draw(layer)
    f = font(True, 60)
    lines = []
    for part in re.split(r"\s+", text):
        lines += wrap(d, part, f, VIDEO_W - 160)
    lh = 80
    box_h = lh * len(lines) + 60
    top = VIDEO_H - 380 - box_h
    d.rounded_rectangle([60, top, VIDEO_W - 60, top + box_h], radius=36, fill=(0, 0, 0, 150))
    _, accent = colors(r["排版色系參考"])
    for i, line in enumerate(lines):
        y = top + 30 + i * lh + lh // 2
        if r["優惠碼"] and r["優惠碼"] in line:  # 碼用輔色，一眼看到
            before, _, after = line.partition(r["優惠碼"])
            x = (VIDEO_W - d.textlength(line, font=f)) / 2
            for seg, col in ((before, "white"), (r["優惠碼"], accent), (after, "white")):
                d.text((x, y), seg, font=f, fill=col, anchor="lm", stroke_width=2, stroke_fill="black")
                x += d.textlength(seg, font=f)
        else:
            d.text((VIDEO_W // 2, y), line, font=f, fill="white", anchor="mm", stroke_width=2, stroke_fill="black")
    return layer


def kenburns(base: Image.Image, t: float, zoom_in: bool) -> Image.Image:
    """t：0→1。慢速推近或拉遠 8%，並稍微平移。"""
    z = 1 + 0.08 * (t if zoom_in else 1 - t)
    w, h = VIDEO_W / z, VIDEO_H / z
    cx = VIDEO_W / 2 + (VIDEO_W - w) / 2 * (0.3 * (t - 0.5))
    cy = VIDEO_H / 2 - (VIDEO_H - h) / 2 * 0.3
    box = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
    return base.resize((VIDEO_W, VIDEO_H), Image.BILINEAR, box=box)


def run_video(args, approved, folder):
    import imageio_ffmpeg
    check_fonts()
    src, dst = folder / "原圖", folder / "成品"
    dst.mkdir(parents=True, exist_ok=True)
    targets = approved if not args.id else approved[approved["提案編號"] == args.id]
    if targets.empty:
        raise SystemExit(f"找不到審核通過的提案 {args.id}")
    for r in targets.to_dict("records"):
        pid, script = r["提案編號"], folder / f"腳本_{r['提案編號']}.md"
        from script_sync import sync_script_from_sheet
        sync_script_from_sheet(pid, str(r.get("活動名稱", "")), script, str(r.get("核准版本") or ""))
        if not script.exists():
            print(f"  {pid}：沒有短影音腳本（未投短影音平台），略過")
            continue
        status, scenes = read_script(script)
        if status != "已確認":
            print(f"  {pid}：腳本狀態「{status}」，行銷確認前不做影片（R24）")
            continue
        total = scenes[-1]["end"]
        if not 15 <= total <= 30:
            print(f"  {pid}：腳本長度 {total:g} 秒，不在 15–30 秒，請修改腳本（R24）")
            continue
        # 同一位模特的圖輪流用（R23）；最後一幕用疊好字的成品直圖，優惠與碼最清楚（R22）
        pool = [p for k in ("直圖", "方圖", "模特") if (p := find_image(src, r, k))]
        archive_old(dst, r)
        final = dst / f"{tag(r)}_直圖.png"
        if not pool or not final.exists():
            print(f"  {pid}：缺少原圖或成品直圖，請先執行 compose")
            continue
        offsets = {int(k): float(v) for k, v in
                   (x.split("=") for x in (args.clip_start or "").split(",") if "=" in x)}
        bases, used_clips = [], []
        for i, s in enumerate(scenes):
            last = i == len(scenes) - 1
            sub = None if last else subtitle_layer(s["字幕"], r)  # 成品直圖已含優惠、碼、日期
            clip = None if last else find_image(src, r, f"分鏡{i + 1}", ("mp4", "mov", "webm"))
            if clip:  # 有 AI 影片片段（Flow／Veo 生成）就用片段，人物真的會動
                # 只留這一幕用得到的那幾秒，而且先存原始小畫面、用到時才放大：
                # 原本整段片段都先放大成 1080×1920 存著，3 段片段要吃 4～5 GB 記憶體，
                # 較慢的電腦會記憶體不足而失敗（lumi 06「產核准短影音」job_failed）。
                reader = imageio_ffmpeg.read_frames(str(clip))
                meta = next(reader)
                fps = meta["fps"]
                length = s["end"] - s["start"]
                dur = int((meta.get("duration") or 0) * fps) / fps  # 與逐格數出的長度一致
                off = offsets.get(i + 1, max(0.0, (dur - length) / 2))  # 預設取片段中段
                first = max(int(off * fps) - 1, 0)
                stop = int((off + length + FADE) * fps) + 2
                frames = []
                for n, raw in enumerate(reader):
                    if n >= stop:
                        break
                    if n >= first:
                        frames.append(raw)
                reader.close()
                if not frames:
                    raise SystemExit(f"{clip.name} 讀不到第 {off:g} 秒之後的畫面，請用 --clip-start 調整")
                bases.append(("clip", (frames, fps, off, first, meta["size"]), sub, s))
                used_clips.append(f"分鏡{i + 1} 用 {clip.name} 的 {off:g}–{off + length:g} 秒")
            else:
                img = Image.open(final) if last else to_portrait(Image.open(pool[i % len(pool)]))
                bases.append(("image", cover(img.convert("RGB"), (VIDEO_W, VIDEO_H)), sub, s))

        out = dst / f"{tag(r)}_短影音.mp4"
        # CRF 20：社群短影音常用品質，15 秒約 10 MB（原本 quality=8 會到 60 MB 以上）
        writer = imageio_ffmpeg.write_frames(str(out), (VIDEO_W, VIDEO_H), fps=FPS, codec="libx264",
                                             pix_fmt_out="yuv420p", quality=None, macro_block_size=8,
                                             output_params=["-crf", "20", "-preset", "medium",
                                                            "-movflags", "+faststart"])
        writer.send(None)

        def frame_of(i, sec):
            kind, data, sub, s = bases[i]
            if kind == "clip":
                frames, fps, off, first, size = data
                k = min(max(int((off + sec - s["start"]) * fps) - first, 0), len(frames) - 1)
                f = cover(Image.frombytes("RGB", size, frames[k]), (VIDEO_W, VIDEO_H))
            else:
                t = (sec - s["start"]) / max(s["end"] - s["start"], 0.1)
                f = kenburns(data, min(max(t, 0), 1), zoom_in=i % 2 == 0)
            if sub is not None:
                f = Image.alpha_composite(f.convert("RGBA"), sub).convert("RGB")
            return f

        for n in range(round(total * FPS)):
            sec = n / FPS
            i = next(k for k, s in enumerate(scenes) if sec < s["end"] or k == len(scenes) - 1)
            f = frame_of(i, sec)
            if i > 0 and sec - scenes[i]["start"] < FADE:  # 與上一幕交叉淡入
                f = Image.blend(frame_of(i - 1, sec), f, (sec - scenes[i]["start"]) / FADE)
            writer.send(f.tobytes())
        writer.close()
        print(f"  {out.relative_to(ROOT)}  ✓ {total:g} 秒、9:16、{len(scenes)} 個分鏡（無聲，旁白見腳本）")
        for u in used_clips:
            print(f"    {u}（可用 --clip-start 1=秒數 調整）")


# ============================================================
# 4. 旁白（Windows 內建中文語音）＋背景音樂，合成有聲版短影音
# ============================================================

def _ffmpeg() -> str:
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def tts_text(s: str) -> str:
    """讓語音念得順：$2,000 → 2000元，去掉 emoji 與多餘符號。"""
    s = re.sub(r"\$\s*([\d,]+)", lambda m: m[1].replace(",", "") + "元", s)
    return re.sub(r"[｜|#*]", " ", s).strip()


def speak(text: str, wav: Path, voice: str = "Microsoft Hanhan Desktop", rate: int = 1) -> float:
    """用 Windows 內建語音（System.Speech）把一句話存成 wav，回傳秒數。"""
    import subprocess
    import wave
    txt = wav.with_suffix(".txt")
    txt.write_text(tts_text(text), encoding="utf-8")
    ps = (f"Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
          f"$s.SelectVoice('{voice}'); $s.Rate = {rate}; $s.SetOutputToWaveFile('{wav}'); "
          f"$s.Speak((Get-Content -Raw -Encoding UTF8 '{txt}')); $s.Dispose()")
    subprocess.run(["powershell.exe", "-NoProfile", "-Command", ps], check=True, capture_output=True)
    txt.unlink()
    with wave.open(str(wav)) as w:
        return w.getnframes() / w.getframerate()


def best_music_start(path: Path, length: float) -> float:
    """找整首歌裡音量最飽滿的一段（略過開頭 3 秒，避開錄影的點擊聲與前奏）。"""
    import subprocess
    import numpy as np
    raw = subprocess.run([_ffmpeg(), "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "8000",
                          "-f", "s16le", "-"], capture_output=True, check=True).stdout
    a = np.frombuffer(raw, dtype=np.int16).astype(float)
    rms = np.sqrt(np.convolve(a ** 2, np.ones(8000) / 8000, mode="valid")[::8000])  # 每秒音量
    n = int(length)
    if len(rms) <= n + 3:
        return 0.0
    win = np.convolve(rms, np.ones(n), mode="valid")
    return float(3 + int(np.argmax(win[3:len(rms) - n - 1])))


def run_audio(args, approved, folder):
    import subprocess
    import sys
    if sys.platform != "win32":
        raise SystemExit("旁白要用 Windows 內建中文語音（Hanhan），這台電腦不是 Windows，略過；無聲版短影音照常可用。")
    if not args.music:
        raise SystemExit("請用 --music 指定背景音樂（mp3、wav，或含聲音的 mp4）")
    music = Path(args.music)
    if not music.exists():
        raise SystemExit(f"找不到音樂檔：{music}")
    targets = approved if not args.id else approved[approved["提案編號"] == args.id]
    for r in targets.to_dict("records"):
        pid = r["提案編號"]
        script, silent = folder / f"腳本_{pid}.md", folder / "成品" / f"{tag(r)}_短影音.mp4"
        if not script.exists() or not silent.exists():
            print(f"  {pid}：缺少腳本或無聲版影片，請先執行 video")
            continue
        status, scenes = read_script(script)
        if status != "已確認":
            print(f"  {pid}：腳本未確認，不做（R24）")
            continue
        total = scenes[-1]["end"]
        tmp = folder / "_audio_tmp"
        tmp.mkdir(exist_ok=True)

        # 旁白：每幕開頭 0.2 秒開始念；超過該幕長度就加速（最多 1.5 倍）
        inputs, filters, labels = [], [], []
        for i, s in enumerate(scenes):
            if not s["旁白"]:
                continue
            wav = tmp / f"vo{i}.wav"
            dur = speak(s["旁白"], wav)
            room = s["end"] - s["start"] - 0.3
            tempo = min(max(dur / room, 1.0), 1.5)
            inputs += ["-i", str(wav)]
            k = len(inputs) // 2 + 1  # 0 = 影片、1 = 音樂
            ms = int((s["start"] + 0.2) * 1000)
            filters.append(f"[{k}:a]atempo={tempo:.3f},adelay={ms}|{ms},apad[v{i}]")
            labels.append(f"[v{i}]")
            print(f"  分鏡 {i + 1}：旁白 {dur:.1f} 秒" + (f"，加速 {tempo:.2f} 倍" if tempo > 1 else ""))
            if dur / tempo > room + 0.1:
                print(f"  ⚠ 分鏡 {i + 1} 旁白加速後仍超出 {dur / tempo - room:.1f} 秒，"
                      f"結尾會被切掉或蓋到下一句：請縮短腳本裡這句旁白")

        start = best_music_start(music, total) if args.music_start is None else args.music_start
        filters.append(f"[1:a]atrim={start}:{start + total},asetpts=PTS-STARTPTS,"
                       f"afade=t=in:d=0.5,afade=t=out:st={total - 1.2}:d=1.2,volume=0.55[bgm]")
        filters.append(f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0,volume=1.6,asplit=2[vo1][vo2]")
        # 旁白出現時自動壓低音樂（ducking）
        filters.append("[bgm][vo1]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=400[duck]")
        # 最後限幅在 -1 dB，避免旁白＋音樂疊加時破音
        filters.append(f"[duck][vo2]amix=inputs=2:normalize=0,atrim=0:{total},alimiter=limit=0.89:level=false[aout]")

        archive_old(folder / "成品", r)
        out = folder / "成品" / f"{tag(r)}_短影音_有聲.mp4"
        cmd = [_ffmpeg(), "-y", "-v", "error", "-i", str(silent), "-i", str(music), *inputs,
               "-filter_complex", ";".join(filters), "-map", "0:v", "-map", "[aout]",
               "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-t", str(total), str(out)]
        subprocess.run(cmd, check=True)
        for f in tmp.iterdir():
            f.unlink()
        tmp.rmdir()
        print(f"  {out.relative_to(ROOT)}  ✓ 背景音樂取 {start:g}–{start + total:g} 秒，旁白 {len(labels)} 句")


def main():
    ap = argparse.ArgumentParser(description="文案與素材產生器")
    ap.add_argument("step", choices=["copy", "compose", "video", "audio"],
                    help="copy：文案／腳本／提示詞；compose：疊字合成方圖直圖；video：依已確認腳本做短影音初稿；"
                         "audio：加上旁白與背景音樂")
    ap.add_argument("--id", help="video／audio：只做某一檔，例如 D261203")
    ap.add_argument("--clip-start", help="video：影片片段從第幾秒開始取，例如 1=4.5,2=1（預設取中段）")
    ap.add_argument("--music", help="audio：背景音樂檔（mp3、wav，或含聲音的 mp4）")
    ap.add_argument("--music-start", type=float, help="audio：音樂從第幾秒開始（預設自動找最飽滿的一段）")
    ap.add_argument("--versions", help="核准版本，例如 D261203=v2,D261204=v1（預設讀活動主檔的「核准版本」欄，空白為 v1）")
    ap.add_argument("--master", help="活動主檔匯出的 xlsx／csv（沒連 Google 試算表時用；預設讀 LUMI_SHEET_ID）")
    ap.add_argument("--month", default="2026-12")
    ap.add_argument("--proposals", help="提案 CSV（預設 data/提案_<月份>_AI草稿.csv）")
    ap.add_argument("--from-json", help="copy：不呼叫 API，改讀存下的 Gemini 回應")
    ap.add_argument("--force", action="store_true", help="copy：覆蓋已存在的腳本檔")
    args = ap.parse_args()

    path = Path(args.proposals) if args.proposals else ROOT / "data" / f"提案_{args.month}_AI草稿.csv"
    path = path if path.is_absolute() else ROOT / path
    approved, skipped = load_approved(path, args.month, args.master)
    approved = apply_versions(approved, args.versions) if not approved.empty else approved
    for s in skipped:
        print(f"略過 {s}")
    if approved.empty:
        raise SystemExit("沒有審核通過的提案，不做素材（R08）")
    folder = OUT / f"素材_{args.month}"
    {"copy": run_copy, "compose": run_compose, "video": run_video, "audio": run_audio}[args.step](args, approved, folder)


if __name__ == "__main__":
    main()
