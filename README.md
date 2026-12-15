# lumi 電商活動提案與投放自動化

把行銷每月「算毛利、產優惠碼、算碼成效、整理五個平台寫週報」這些重複工作，交給依逐字稿規則寫成的程式。
規則都放在 `config/`，行銷可以自己改數字，不用動程式。

五項驗收全部完成：

| 驗收項目 | 指令 | 產出 |
| --- | --- | --- |
| 12 月活動提案 | `python src/proposal_gen.py --month 2026-12` | `data/提案_2026-12_AI草稿.csv`（5 案：核准 3、退回 2） |
| 12 月活動優惠碼 | `python src/coupon_gen.py --proposals data/提案_2026-12_AI草稿.csv` | `outputs/優惠碼_2026-12.txt`、`優惠碼設定_2026-12.xlsx`、`2026年優惠規劃_更新.xlsx` |
| 10 月優惠碼使用成效 | `python src/coupon_report.py --month 2026-10` | `outputs/優惠碼成效_2026-10.xlsx` |
| 12 月文案素材＋短影音 | `python src/creative_gen.py copy／compose／video／audio` | `outputs/素材_2026-12/`（文案、方圖、直圖、短影音：D261202 雙享組、D261203 跨年） |
| 11/16–11/22 投廣週報 | `python src/weekly_report.py --today 2026-11-27` | `outputs/投廣週報_2026-11-16_2026-11-22.xlsx`、主管摘要 `.md`、`平台每日明細_2026-11-16_2026-11-22.csv`（統一格式＋換算說明） |
| （延伸）加碼後追蹤 | `python src/scale_monitor.py --today 2026-11-27` | `outputs/加碼追蹤_2026-11-27.xlsx` |
| （加分）活動毛利檢討：實際 vs 提案預估 | `python src/margin_review.py --today 2026-11-27` | `outputs/活動毛利檢討_2026-11-27.xlsx` |
| （加分）素材 A/B 比較 | `python src/ab_test.py --today 2026-11-27` | `outputs/素材AB比較_2026-11-27.xlsx` |
| （加分）素材淨貢獻：近一個月哪支素材真的有賺 | `python src/creative_profit.py --today 2026-11-27` | `outputs/素材淨貢獻_2026-11-27.xlsx` |

**一次跑完：`python run_all.py`**（約 40 秒）

- 不呼叫任何 AI API：提案用 `data/AI回應/` 存下的 Gemini 回應重算毛利，圖片與影片片段用已生成的檔案，展示時不怕額度用完或模型滿載
- 不覆蓋主管核准結果（`data/提案_2026-12_AI草稿.csv`）；重算結果另存 `outputs/提案_2026-12_毛利重算.csv`
- 旁白需要 Windows 內建中文語音「Hanhan」（設定 → 時間與語言 → 語音，確認已安裝「中文（台灣）」）；
  其他電腦這一步會略過，無聲版短影音照常產出
- 人工步驟不在 run_all 裡：主管核准、碼貼後台、生圖與影片片段、行銷確認腳本
- **會覆蓋的**：`outputs/` 下的報表、`素材_*/成品/` 的方圖直圖與短影音（由原圖重新疊字產生）。
  **不會動的**：`data/`（提案與核准結果）、`素材_*/原圖/`、文案 Excel、腳本、生圖提示詞
- 疊字需要中文字型（Windows 微軟正黑體、Mac 蘋方、Linux Noto Sans CJK），都沒有就停止、不覆蓋成品。
  Mac 用蘋方疊字會和原本略有不同：**沒有要改素材的話，不要 commit `成品/` 的變更**（`git restore outputs/` 可還原）
- 原本的示範提案 `data/提案_2026-12.csv` 仍保留，可用 `python src/coupon_gen.py --proposals data/提案_2026-12.csv` 對照

### 12 月活動提案（Gemini）

```powershell
python src/proposal_gen.py --month 2026-12
```

產出 `data/提案_2026-12_AI草稿.csv`（4–6 案，審核狀態皆為「草稿」），以及 Gemini 原始回應 `data/AI回應/提案_AI回應_2026-12.json`。

- **程式**先算上月熱銷／滯銷、冷門課程、常見購物籃、12 月既有檔期與已退回內容（R02），交給 Gemini 發想
- **Gemini** 寫名稱、日期、對象、優惠、主副標、排版色系、模特參考、投放平台，並挑 3 種購買組合（R01、R03）
- **程式**依成本表算每個組合的實付、成本、毛利、毛利率，再算「最慘疊加毛利」（期間內所有自動折扣＋最傷的一組碼＋LINE 購物金＋KOC 分潤）並打紅黃綠燈（R04、R06、R07）
- 格式不對、碼重複、組合用不到優惠、紅燈、沿用被退回的內容（P2623）→ 自動把錯誤丟回 Gemini 修正（次數見 `rules.toml` 的 `[proposal]`）

前 14 欄與 `data/提案_2026-12.csv` 相同，後面加上 R03 其餘欄位與毛利試算。主管核准後把審核狀態改成「審核通過」，就能直接產碼：
`python src/coupon_gen.py --proposals data/提案_2026-12_AI草稿.csv`

### 12 月文案與素材（R20–R25，只做審核通過的提案）

```powershell
python src/creative_gen.py copy --month 2026-12      # Gemini 寫各平台文案、短影音腳本、生圖提示詞
python src/creative_gen.py compose --month 2026-12   # 程式裁圖並疊上主副標、優惠、優惠碼
```

產出在 `outputs/素材_2026-12/`：`文案_2026-12.xlsx`、`生圖提示詞_2026-12.md`、`腳本_D2612xx.md`、`成品/` 方圖與限動直圖。
- 程式檢核：需輸入碼的活動，碼一定要出現在文案與短影音字幕（R22）；腳本 15–30 秒（R24）
- 生圖：免費方案的金鑰不能呼叫生圖模型，所以照 `生圖提示詞_2026-12.md` 到 AI Studio 手動生成，
  存成 `原圖/D2612xx_方圖.png`、`D2612xx_直圖.png` 再跑 `compose`；方圖、直圖都附上同一張模特參考圖（R23）
- 碼與標題由程式疊字，不讓 AI 畫字（避免錯字）；還沒放圖時會用提案主色當底預覽版型
- 腳本由行銷修改後，把檔案裡的「狀態：待確認」改成「狀態：已確認」才做影片（R24）

短影音初稿（只做「已確認」的腳本）：

```powershell
python src/creative_gen.py video --month 2026-12 --id D261203
```

依腳本分鏡秒數，用同一位模特的原圖做慢速推近／拉遠＋交叉淡入，疊上字幕（碼用輔色標出）；
最後一幕用疊好字的成品直圖，優惠、碼、日期都在畫面上（R22）。輸出 `成品/D2612xx_短影音.mp4`（1080×1920、無聲）。

加上旁白與背景音樂（旁白用 Windows 內建中文語音「Hanhan」念腳本的旁白欄；音樂請用可商用的檔案）：

```powershell
python src/creative_gen.py audio --month 2026-12 --id D261203 --music "C:\路徑\音樂.mp3"
```

自動挑音樂最飽滿的一段、頭尾淡入淡出；旁白出現時自動壓低音樂；峰值限制在 -1 dB。輸出 `成品/D2612xx_短影音_有聲.mp4`。

**金鑰**：到 Google AI Studio 申請 API key，在專案根目錄建立 `.env`，寫一行 `GEMINI_API_KEY=你的金鑰`（`.env` 已排除，不會上傳 GitHub）。
不呼叫 API 的用法：`--prompt-only` 只輸出提示詞；`--from-json data/AI回應/提案_AI回應_2026-12.json` 用存下的回應重算毛利。

### n8n 自動排程（環節 5、6）

| 工作流 | 時間 | 內容 |
| --- | --- | --- |
| `n8n/週報推播.json` | 每週一 9:00 | 產上週投廣週報，寄主管摘要 |
| `n8n/碼成效月報.json` | 每月 1 日 9:00 | 算上個月優惠碼成效；有異常（零使用、超過限用次數…）主旨加 ⚠，零使用的碼放在信件最上面 |

n8n 跑在 Docker 裡，沒有 Python，所以由本機的橋接程式代跑（只開放固定程式、只聽本機）：

1. 開一個終端機執行 `python src/n8n_bridge.py`，保持開著
2. n8n 匯入上面的工作流 JSON
3. 點寄信節點：新增 SMTP 憑證（Gmail：`smtp.gmail.com`、埠 465、SSL，密碼用 Google 帳戶的「應用程式密碼」），填寄件與收件信箱
4. 按「Execute workflow」用手動觸發測試；沒問題再把工作流切成 Active，之後依排程自動寄出

週報日期目前固定 `today=2026-11-27`（題目資料只到 11 月）；接上真實資料後，把 HTTP 節點的 today 改成 `{{ $now.toFormat('yyyy-MM-dd') }}`。
碼成效月報用 `$now` 自動算「上個月」，不用改。

---

### 本機 n8n 串接與 LINE 主管審核

- `src/n8n_jobs.py`：本機工作接收端（只聽 `127.0.0.1:8791`，以 `LUMI_JOB_TOKEN` 驗證），n8n 的 lumi 01–04 透過它跑提案、碼成效、週報、全流程重跑
- `n8n/05-google-master-read.json`：讀 Google 活動主檔；`n8n/06-line-approval.json`：LINE 主管審核，核准／要修改／退回後自動回寫活動主檔並通知行銷、設計師（R05、R08、R09）
- 對外用 ngrok 固定網域把 LINE webhook 轉到本機 n8n；活動主檔另有 Apps Script 儀表板分頁
- 設定步驟、需要的環境變數與憑證見 [`n8n/README.md`](n8n/README.md)（金鑰、Token 都不放在檔案裡）

## 第一次使用（Windows + VS Code）

1. 安裝 **Python 3.11 以上**（https://www.python.org/downloads/ ，安裝時勾選「Add python.exe to PATH」）。
2. 用 VS Code 開啟 `ecommerce-campaign-automation` 資料夾（檔案 → 開啟資料夾）。
3. 開啟終端機（檢視 → 終端機），依序輸入：

```powershell
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python run_all.py
```

4. 結果在 `outputs/` 資料夾，用 Excel 開啟即可。

> 若 `activate` 出現「無法載入，因為這個系統上已停用指令碼執行」，先執行：
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`，再重試。

## 上傳到 GitHub

1. VS Code 左側「原始碼控制」圖示 → **Publish to GitHub**。
2. 選 Public 或 Private 皆可：`data/` 內的訂單、成本、廣告資料都是**虛構的課程案例**，不含真實公司或會員資料。
   若日後換成真實資料，請改用 **Private repository**。`.env`（Gemini 金鑰）已排除，不會上傳。
3. `outputs/` 大多可重跑產生，已在 `.gitignore` 排除；但 `outputs/素材_*/`（手動生成的圖、行銷改過的文案與腳本、成品）無法重現，**會上傳**。

---

## 資料夾結構

```
ecommerce-campaign-automation/
├─ config/
│  ├─ rules.toml          規則：毛利燈號、碼格式、使用次數、加碼/暫停條件（可自行調整）
│  └─ platforms.toml      五個廣告平台的欄位對照、日期格式、含稅設定
├─ data/
│  ├─ 官網訂單匯出_*.csv、2026年優惠規劃.xlsx、商品成本表.xlsx
│  ├─ 廣告平台匯出/平台A～E_*.csv
│  ├─ 提案_2026-12.csv     12 月提案（示範：含核准、待審、退回）
│  └─ 加碼紀錄.csv         行銷在平台加碼後記一筆（示範：假設 11/24 依週報加碼兩支）
├─ src/
│  ├─ common.py           讀檔、拆商品明細、依生效日取成本、解析優惠內容
│  ├─ margin.py           最慘疊加毛利試算
│  ├─ proposal_gen.py     活動提案（Gemini 發想＋程式算毛利）
│  ├─ ads.py              五平台資料標準化
│  ├─ coupon_report.py    優惠碼成效
│  ├─ coupon_gen.py       優惠碼產生
│  ├─ weekly_report.py    投廣週報
│  ├─ scale_monitor.py    加碼追蹤
│  ├─ margin_review.py    活動毛利檢討（實際 vs 提案預估）
│  ├─ ab_test.py          素材 A/B 比較
│  └─ creative_profit.py  素材淨貢獻（月底回饋）
└─ outputs/               產出結果（只有 素材_*/ 會上傳 GitHub，其餘重跑即可）
```

## 每支程式遵守的逐字稿規則

**優惠碼成效（R18、R19）**
- 業績、成本、毛利只算「已完成」訂單；取消、退貨列出筆數但不計入
- 成本依下單日當時有效的成本（玻尿酸精華 9/1 起 $330）
- KOC 分潤 = 完成訂單實付 × 10%
- 自動檢查異常：超過每會員限用次數、活動期間外使用、規劃表查無此碼、設定不可併用卻被併用、當月零使用

**優惠碼產生（R08、R10–R17）**
- 只處理「審核通過」的提案；草稿、待審、退回一律不產碼
- 只有需結帳輸入的類型（活動碼、KOC 碼、生日碼）才產碼
- 碼 = `lumi` + 代碼關鍵字，無空格；與歷史碼重複自動加年月尾碼並標示
- 每碼可用次數、每會員限用、到期日（結束日 23:59）由活動類型自動帶出
- 試算「最慘疊加毛利」決定可否與自動折扣併用：期間內所有自動折扣＋本碼＋LINE 購物金（KOC 再扣分潤）
- 已核准提案登記回優惠規劃表（另存 `2026年優惠規劃_更新.xlsx`，不覆蓋原檔）
- 碼最後由行銷貼進官網後台（後台沒有 API，R17）

**投廣週報（R26–R37）**
- 報告週期 = 上週一～週日，比較再前一週；本週一到今天另附參考、不比較
- 欄位依 `platforms.toml` 統一；平台 B「轉換」= 購買；平台 E 花費含 5% 稅已還原
- 加好友廣告只看好友加入數，不算進整體平均
- 新素材不比上週，標「新投放」；花費 ≥ $1,000 且 0 購買標「需觀察」
- CPA < 整體、ROAS > 整體、購買 ≥ 50 → 加碼 10–15%，至少觀察 48 小時
- 每週加碼＋暫停合計最多 3 支
- 第一頁是給主管的摘要，後面是明細

## 假設（可在 config/rules.toml 調整）

| 項目 | 目前設定 | 原因 |
| --- | --- | --- |
| 毛利燈號 | 最慘 ≥ 30% 綠燈、0–30% 黃燈、< 0 紅燈 | 主管只說不要賠錢；滿 $3,000 折 $400 曾因毛利太低被退回 |
| 整體平均 | 不含加好友廣告 | 加好友廣告不以購買判斷 |
| 每週調整上限 | 3 支 | 逐字稿只說「不要同時調太多支」 |
| 暫停候選 | 本週 ROAS < 1 | 逐字稿未明訂暫停條件 |
| 品牌字加碼 | 排在最後 | 品牌字的量受品牌搜尋量限制 |
