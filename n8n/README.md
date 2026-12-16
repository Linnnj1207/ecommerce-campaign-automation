# lumi 本機 n8n

工作流使用 n8n 的 HTTP Request 節點呼叫同一台電腦上的 Python 接收端。n8n 編輯器使用 `http://localhost:5678`，Python 工作接收端只監聽 `127.0.0.1:8791`。

| 檔案 | 工作流 | 執行內容 |
| --- | --- | --- |
| `00-master.json` | lumi 00 | 驗收五大流程一條龍，順序對齊業務流程：① 12 月提案 → 審核關卡（讀 Google 活動主檔「審核狀態」，也就是 lumi 06 LINE 核准後回寫的欄位；只有「審核通過」才往下，R08；試算表讀不到時改用本機提案檔）→ ② 12 月優惠碼 → ④ 文案腳本草稿、方圖直圖疊字、短影音 → ⑤ 11/16–11/22 週報（每週）→ ③ 10 月碼成效（每月初）→ 更新儀表板資料與展示首頁 → 五項產出彙整 |
| `01-proposal.json` | lumi 01 | 用保存的 AI 回應重算 12 月提案 |
| `02-coupon-report.json` | lumi 02 | 產出 10 月優惠碼成效 |
| `03-ads-report.json` | lumi 03 | 產出 11/16–11/22 投放週報 |
| `04-replay.json` | lumi 04 | 用案例的示範審核資料重跑提案、產碼、素材及報表 |
| `05-google-master-read.json` | lumi 05 | 讀取 Google 活動主檔的活動編號與名稱 |
| `06-line-approval.json` | lumi 06 | LINE 主管審核：送審卡片、核准／要修改／退回按鈕、回寫活動主檔、通知行銷與設計師（R05、R08、R09）；核准後自動產優惠碼、文案腳本、方圖直圖、短影音，同步 GitHub，回寫優惠碼設定並登記到「優惠規劃（參考）」；行銷的發佈按鈕轉給 lumi 07 |
| `07-marketing-publish.json` | lumi 07 | 行銷確認發佈（LINE）：每 15 分鐘找「素材狀態＝設計已確認」的活動推卡片給行銷（立即發佈／選擇時間）→ 寫「預定發佈時間」；行銷確認的新腳本自動重產短影音、同步 GitHub、通知設計檢查（已上 YouTube 則只提醒） |
| `youtube-upload.json` | — | 短影音 → YouTube 自動上架：每 15 分鐘檢查，審核通過＋可交付＋平台含短影音＋預定發佈時間已到，從 Drive 下載有聲版上傳（私人），回寫連結並 LINE 提醒行銷到 YouTube Studio 公開 |
| `週報推播.json` | — | 每週一自動產週報並寄主管摘要（搭配 `src/n8n_bridge.py`） |
| `碼成效月報.json` | — | 每月 1 日自動算上月碼成效，異常與零使用寄信警示（搭配 `src/n8n_bridge.py`） |

工作流 04 是展示流程。它從本機 CSV 讀取示範審核結果，並依保存的圖片和已確認腳本產出素材。

## 匯入到其他本機 n8n

1. 從專案資料夾執行 `python src/n8n_jobs.py`。先在執行環境設定一組隨機 `LUMI_JOB_TOKEN`（至少 24 字元）。
2. 匯入 01–04：HTTP Request 節點選 Header Auth 憑證，名稱填 `X-Lumi-Job-Token`，值與 Python 執行環境的權杖相同。結果寫到 `outputs/`。
3. 05、06 的 `YOUR_SHEET_ID` 改成你的 Google 活動主檔 ID（網址 `/d/` 與 `/edit` 中間那串），並選「Google Sheets OAuth2」憑證。

## LINE 主管審核（lumi 06）

1. 對外網址：LINE 只能呼叫公開 HTTPS。本機用 ngrok 固定網域：
   `ngrok http --url=<你的 ngrok 網域> 5678`
2. n8n 啟動時設定 `WEBHOOK_URL=https://<你的 ngrok 網域>/`、`N8N_PROXY_HOPS=1`；Google 登入要回到本機，另設 `N8N_EDITOR_BASE_URL=http://localhost:5678/`（Google OAuth 用戶端的重新導向 URI 填 `http://localhost:5678/rest/oauth2-credential/callback`）。
3. 「LINE 送出」節點建立 Header Auth 憑證：Name `Authorization`、Value `Bearer ` + Channel access token（不要寫進檔案）。
4. LINE Developers → Messaging API → Webhook URL 填 `https://<你的 ngrok 網域>/webhook/line-approval`，開啟 Use webhook 並按 Verify。
5. 組員加官方帳號好友或傳「id」，機器人會回覆自己的 userId；填進「設定」節點的 `allen`、`marketing`、`designer`、`approvers`（檔案內已清空）。
6. 啟用流程後，按「送出待審提案」把活動主檔「審核狀態＝待審」的活動推給主管。
   注意：n8n 2.x 的 Code 節點沒有 `URLSearchParams`，按鈕資料改用字串拆解。

`src/line_webhook.py`（＋`Dockerfile`）是另一種做法：部署到雲端的固定 HTTPS 接收端，驗證 LINE 簽章（`LINE_CHANNEL_SECRET` 從環境變數讀）後再轉給 n8n。

## 遠端觸發（別台電腦按試算表／網站 → 五樓電腦跑 n8n）

試算表和活動網頁（Apps Script）都在 Google 伺服器上執行，所以五樓電腦一定要有公開 HTTPS 網址（ngrok，和上面 LINE 用同一個網域即可）。

五樓電腦要開著：n8n、ngrok、`src/n8n_jobs.py`（00–05）；週報推播／碼成效月報另需 `src/n8n_bridge.py`。

| 流程 | Webhook 路徑 |
|---|---|
| lumi 00–05 | `/webhook/lumi-00` … `/webhook/lumi-05` |
| lumi 06 送出待審提案 | `/webhook/lumi-06`（網頁按「送審」自動呼叫，只推該檔；試算表選單推全部待審） |
| 週報推播／碼成效月報 | `/webhook/lumi-weekly`、`/webhook/lumi-coupon` |
| 週報給主管 | `/webhook/lumi-weekly-manager` |
| 設計素材下載與換圖 | `/webhook/lumi-design-image` |
| lumi 07 發佈按鈕（由 06 轉入） | `/webhook/lumi-publish` |
| lumi 07 即時檢查腳本 | `/webhook/lumi-07-script`（網頁「確認腳本／儲存並確認」自動呼叫；每 15 分鐘例行檢查照舊） |
| 週報推播（寄信） | `/webhook/lumi-weekly`（試算表選單「週報推播（寄信給主管）」） |

## 行銷確認發佈與 YouTube 上架（lumi 07、youtube-upload）

1. 活動主檔需要欄位：`素材狀態`、`發佈通知`（AF）、`預定發佈時間`（AG）、`YouTube 狀態`（AD）、`YouTube 連結`（AE）、`腳本套用時間`；另需「腳本修改紀錄」分頁。
2. 07 與 youtube-upload 的 Code 節點內有 `MKT`（行銷）、`DES`（設計）userId，檔案內已換成 `REPLACE_WITH_LINE_USER_ID_2/3`，匯入後改成實際值（與 06「設定」相同）。
3. youtube-upload 需 Google Drive 與 YouTube OAuth2 憑證。YouTube API 專案未通過稽核前，影片一律上傳成「私人」（`AUTO_PUBLIC = false`）。
4. 行銷在 LINE 按「立即發佈／選擇發佈時間」→ 06 收到 postback 後轉 `/webhook/lumi-publish` → 07 寫入預定發佈時間 → 時間到後 youtube-upload 上傳。

> LINE userId 對照：`REPLACE_WITH_LINE_USER_ID_1`＝主管、`_2`＝行銷、`_3`＝設計；Email 換成 `example.invalid` 佔位字。

1. 重新匯入上述流程，每支多了「遠端觸發（試算表／網站）」節點，和「手動執行」接到同一步。
2. 建立 Header Auth 憑證「lumi 遠端觸發金鑰」：Name `X-Lumi-Key`、Value 自訂長密碼（不要寫進檔案），各節點選它。
3. 每支流程設成 Active（`/webhook-test/` 只在編輯器按 Listen 時有效）。
4. lumi 06：在「送出待審提案」旁加一個 Webhook 節點（POST、路徑 `lumi-06`、Header Auth 選同一個憑證、Respond Immediately），接到「送出待審提案」的下一步。
5. Apps Script：把 `apps_script/Remote.gs` 加進活動主檔的專案，指令碼屬性填 `N8N_BASE`（`https://<ngrok 網域>`）、`N8N_KEY`；在 `onOpen()` 加 `remoteAddMenu_();`。活動網頁用 `google.script.run.webRunN8n('lumi-00')`。
6. 測試：`curl -X POST -H "X-Lumi-Key: <金鑰>" https://<ngrok 網域>/webhook/lumi-00`

## Google 試算表儀表板

活動主檔另有 Apps Script 儀表板分頁（擴充功能 → Apps Script）：一頁看每檔活動走到哪（提案→審核→優惠碼→素材→上線→成效）、風險燈號（最慘疊加毛利、時間重疊、碼到期／零使用／超用）、投廣週報重點、上月碼成效、素材淨貢獻排行（R05–R09、R13、R16、R18、R19、R26–R38）。打開檔案或切到儀表板分頁時自動更新，也可按選單「lumi → 更新儀表板」。
