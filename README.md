# lumi 電商活動提案與投放自動化

把行銷每月「算毛利、產優惠碼、算碼成效、整理五個平台寫週報」這些重複工作，交給依逐字稿規則寫成的程式。
規則都放在 `config/`，行銷可以自己改數字，不用動程式。

本版涵蓋三項純規則計算的驗收：

| 驗收項目 | 指令 | 產出 |
| --- | --- | --- |
| 10 月優惠碼使用成效 | `python src/coupon_report.py --month 2026-10` | `outputs/優惠碼成效_2026-10.xlsx` |
| 12 月活動所需優惠碼 | `python src/coupon_gen.py --proposals data/提案_2026-12.csv` | `outputs/優惠碼_2026-12.txt`、`優惠碼設定_2026-12.xlsx`、`2026年優惠規劃_更新.xlsx` |
| 11/16–11/22 投廣週報 | `python src/weekly_report.py --today 2026-11-27` | `outputs/投廣週報_2026-11-16_2026-11-22.xlsx`、主管摘要 `.md` |
| （延伸）加碼後追蹤 | `python src/scale_monitor.py --today 2026-11-27` | `outputs/加碼追蹤_2026-11-27.xlsx` |

一次跑完：`python run_all.py`

> 廣告文案、素材圖、短影音需要串接 AI（Gemini）與流程工具（n8n），屬於下一階段。

### 12 月活動提案（Gemini）

```powershell
python src/proposal_gen.py --month 2026-12
```

產出 `data/提案_2026-12_AI草稿.csv`（4–6 案，審核狀態皆為「草稿」），以及 Gemini 原始回應 `outputs/提案_AI回應_2026-12.json`。

- **程式**先算上月熱銷／滯銷、冷門課程、常見購物籃、12 月既有檔期與已退回內容（R02），交給 Gemini 發想
- **Gemini** 寫名稱、日期、對象、優惠、主副標、排版色系、模特參考、投放平台，並挑 3 種購買組合（R01、R03）
- **程式**依成本表算每個組合的實付、成本、毛利、毛利率，再算「最慘疊加毛利」（期間內所有自動折扣＋最傷的一組碼＋LINE 購物金＋KOC 分潤）並打紅黃綠燈（R04、R06、R07）
- 格式不對、碼重複、組合用不到優惠、紅燈、沿用被退回的內容（P2623）→ 自動把錯誤丟回 Gemini 修正（次數見 `rules.toml` 的 `[proposal]`）

前 14 欄與 `data/提案_2026-12.csv` 相同，後面加上 R03 其餘欄位與毛利試算。主管核准後把審核狀態改成「審核通過」，就能直接產碼：
`python src/coupon_gen.py --proposals data/提案_2026-12_AI草稿.csv`

**金鑰**：到 Google AI Studio 申請 API key，在專案根目錄建立 `.env`，寫一行 `GEMINI_API_KEY=你的金鑰`（`.env` 已排除，不會上傳 GitHub）。
不呼叫 API 的用法：`--prompt-only` 只輸出提示詞；`--from-json outputs/提案_AI回應_2026-12.json` 用存下的回應重算毛利。

---

## 第一次使用（Windows + VS Code）

1. 安裝 **Python 3.11 以上**（https://www.python.org/downloads/ ，安裝時勾選「Add python.exe to PATH」）。
2. 用 VS Code 開啟 `lumi-automation` 資料夾（檔案 → 開啟資料夾）。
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
3. `outputs/` 已在 `.gitignore` 排除，不會上傳；需要時重新執行即可產生。

---

## 資料夾結構

```
lumi-automation/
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
│  └─ scale_monitor.py    加碼追蹤
└─ outputs/               產出結果（不上傳 GitHub）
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
