"""Build a local navigation page and readable proposal from the replay outputs."""
from __future__ import annotations

import csv
from html import escape
from urllib.parse import quote

import pandas as pd

from common import DATA, OUT, load_config

MONTH = "2026-12"
CREATIVE = f"素材_{MONTH}"
STYLE = """
*{box-sizing:border-box}body{margin:0;background:#f6f4ee;color:#18372f;
font:16px/1.65 'Microsoft JhengHei',system-ui,sans-serif}
main{max-width:1080px;margin:auto;padding:48px 24px 84px}
h1{font-size:clamp(30px,5vw,50px);line-height:1.15;margin:.5em 0}
h2{margin-top:2em}a{color:#236451;text-underline-offset:4px}
nav{display:grid;gap:8px;border-block:1px solid #adbbb1;padding:16px 0}
details{border-bottom:1px solid #adbbb1;padding:12px 0}
summary{cursor:pointer;font-size:18px;font-weight:700}
dl{display:grid;grid-template-columns:minmax(104px,150px) 1fr;gap:8px 12px}
dt{font-weight:700}dd{margin:0;overflow-wrap:anywhere}
table{border-collapse:collapse;width:100%}th,td{text-align:left;border-bottom:1px solid #cad2ca;padding:8px}
figure{margin:20px 0;display:flex;gap:12px;align-items:start;flex-wrap:wrap}
figure img{height:clamp(94px,24vw,250px);max-width:100%;object-fit:contain}
.small{color:#45625a}
@media(max-width:650px){.table{overflow:auto}td,th{min-width:84px}}
"""
LINKS = (
    ("後台匯入碼", f"優惠碼_{MONTH}.txt"),
    ("優惠碼設定與併用試算", f"優惠碼設定_{MONTH}.xlsx"),
    ("更新後的年度優惠規劃", "2026年優惠規劃_更新.xlsx"),
    ("10 月優惠碼使用成效", "優惠碼成效_2026-10.xlsx"),
    ("12 月各平台文案", f"{CREATIVE}/文案_{MONTH}.xlsx"),
    ("11/16–11/22 投廣週報", "投廣週報_2026-11-16_2026-11-22.xlsx"),
    ("11/16–11/22 投廣週報主管摘要", "投廣週報_主管摘要_2026-11-16.md"),
    ("11/27 加碼追蹤示範", "加碼追蹤_2026-11-27.xlsx"),
)
FIELDS = ("優惠內容","門檻","對象","投放平台","主標","副標","發想依據","排版色系參考",
          "模特參考","最慘情境","最慘毛利率","系統檢核","主管意見")


def version(row):
    """R05：素材綁定核准版本；提案檔沒有版本欄或空白時為 v1。"""
    return (row.get("核准版本") or "").strip().lower() or "v1"


def creative(pid, ver, suffix):
    """先找含核准版本的檔名（D261203_v1_方圖.png），沒有才找舊檔名。舊版/ 資料夾裡的不會被找到。"""
    for name in (f"{CREATIVE}/成品/{pid}_{ver}_{suffix}", f"{CREATIVE}/成品/{pid}_{suffix}"):
        if (OUT / name).is_file():
            return name
    return ""


def link(label, target):
    return f'<a href="{quote(target)}">{escape(label)}</a>'


def proposal(row, issued_codes, code_types):
    pid, status = row["提案編號"], row["審核狀態"]
    title = escape(f"{pid}　{row['活動名稱']}　·　{status}")
    fields = f"<dt>日期</dt><dd>{escape(row['開始日'])} 至 {escape(row['結束日'])}</dd>"
    fields += "".join(f"<dt>{key}</dt><dd>{escape(row[key])}</dd>" for key in FIELDS if row.get(key))
    baskets = ""
    for i in range(1,4):
        keys = (f"組合{i}",) + tuple(f"組合{i}_{k}" for k in ("原價","實付","成本","毛利","毛利率","最慘疊加毛利率"))
        baskets += "<tr>" + "".join(f"<td>{escape(row[k])}</td>" for k in keys) + "</tr>"
    files = []
    needs_code = row["優惠類型"] in code_types
    if status == "審核通過" and (not needs_code or pid in issued_codes):
        for kind in ("方圖", "直圖"):
            name = creative(pid, version(row), f"{kind}.png")
            if name:
                files.append(f'<a href="{quote(name)}"><img src="{quote(name)}" alt="{kind}"></a>')
        assets = "<figure>" + "".join(files) + "</figure>"
        video = creative(pid, version(row), "短影音.mp4")
        if "短影音" in row["投放平台"] and video:
            assets += link("播放直式短影音", video) + "　" + link("查看確認腳本", f"{CREATIVE}/腳本_{pid}.md")
    else:
        assets = ""
    return f"""<details{" open" if pid == "D261203" else ""}><summary>{title}</summary>
<dl>{fields}</dl>
<div class="table"><table><thead><tr><th>購買組合</th><th>原價</th><th>實付</th><th>成本</th><th>毛利</th><th>毛利率</th><th>疊加最慘毛利率</th></tr></thead><tbody>{baskets}</tbody></table></div>
{assets}</details>"""


def main():
    with (DATA / f"提案_{MONTH}_AI草稿.csv").open(encoding="utf-8-sig", newline="") as handle:
        records = list(csv.DictReader(handle))
    nav = "".join(link(label,target) for label,target in LINKS)
    codes = pd.read_excel(OUT / f"優惠碼設定_{MONTH}.xlsx", sheet_name="優惠碼設定")
    issued_codes = set(codes["提案"])
    code_types = load_config("rules.toml")["coupon"]["code_types"]
    content = "".join(proposal(row, issued_codes, code_types) for row in records)
    html = f"""<!doctype html><html lang="zh-Hant"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>lumi 驗收與展示</title><style>{STYLE}</style><main>
<p class="small">案例基準日 2026 年 11 月 27 日</p><h1>lumi 電商活動驗收</h1>
<p>提案核准與腳本確認沿用原專案的示範紀錄。金額為新台幣。</p>
<h2>報表、文案與後台匯入</h2><nav>{nav}</nav>
<h2>12 月提案</h2><p class="small">30% 是示範毛利警戒線。疊加結果以列出的購買組合與程式掃描的購物籃為準。</p>
{content}</main></html>"""
    (OUT / "展示首頁.html").write_text(html, encoding="utf-8")


if __name__ == "__main__":
    main()

