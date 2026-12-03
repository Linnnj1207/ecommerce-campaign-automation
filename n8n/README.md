# lumi 本機 n8n

工作流使用 n8n 的 HTTP Request 節點呼叫同一台電腦上的 Python 接收端。n8n 編輯器使用 `http://localhost:5678`，Python 工作接收端只監聽 `127.0.0.1:8791`。

| 工作流 | 執行內容 |
| --- | --- |
| 01 | 用保存的 AI 回應重算 12 月提案 |
| 02 | 產出 10 月優惠碼成效 |
| 03 | 產出 11/16–11/22 投放週報 |
| 04 | 用案例的示範審核資料重跑提案、產碼、素材及報表 |

工作流 04 是展示流程。它從本機 CSV 讀取示範審核結果，並依保存的圖片和已確認腳本產出素材。

## 匯入到其他本機 n8n

從 `lumi` 資料夾使用準備好原專案依賴的 Python 執行 `python src/n8n_jobs.py`。先在執行環境設定一組隨機 `LUMI_JOB_TOKEN`。

將本資料夾的四個 JSON 匯入同一台電腦上的 n8n，在 HTTP Request 節點選擇 Header Auth 憑證，名稱填 `X-Lumi-Job-Token`，值與 Python 執行環境的權杖相同。每個工作流可手動執行，結果寫到本機 `lumi/outputs`。

## LINE 與 Google 主檔

正式 LINE 回傳要先到固定的公開 HTTPS 接收端。接收端驗證 LINE 簽章，再交給本機 n8n。n8n 屆時依活動編號和送審版本讀取 Google 主檔，核准後才回寫及通知設計師。Google OAuth、固定入口、正式通知對象仍需配置。報表目前使用案例日期，尚未啟用定時觸發。
