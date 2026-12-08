/**
 * 遠端觸發五樓電腦的 n8n（試算表選單＋活動網頁共用）
 *
 * 放在活動主檔綁定的 Apps Script 專案，和「程式碼.gs」「WebApp.gs」並存。
 * 指令碼屬性（專案設定 → 指令碼屬性），不要寫進程式碼：
 *   N8N_BASE = https://<ngrok 網域>        （結尾不要加 /）
 *   N8N_KEY  = 和 n8n「lumi 遠端觸發金鑰」憑證相同的值
 *
 * 試算表選單：在「程式碼.gs」的 onOpen() 裡加一行 remoteAddMenu_();
 *            （沒有 onOpen 的話，自己新增 function onOpen() { remoteAddMenu_(); }）
 * 活動網頁：Index.html 用 google.script.run.withSuccessHandler(...).webRunN8n('lumi-00')
 */

var REMOTE_JOBS = {
  'lumi-00': 'lumi 00 驗收五大流程',
  'lumi-01': 'lumi 01 12 月提案重算',
  'lumi-02': 'lumi 02 10 月優惠碼成效',
  'lumi-03': 'lumi 03 11 月投放週報',
  'lumi-04': 'lumi 04 案例全流程重跑',
  'lumi-05': 'lumi 05 讀取 Google 活動主檔',
  'lumi-06': 'lumi 06 送出待審提案（LINE）',
  'lumi-weekly': '週報推播（寄信給主管）',
  'lumi-coupon': '優惠碼成效月報（寄信）'
};

/** 給網頁呼叫：回傳 { ok, message } */
function webRunN8n(job) {
  requireWebRole_(['主管', '行銷']);
  if (!REMOTE_JOBS[job]) return { ok: false, message: '沒有這個流程：' + job };
  var props = PropertiesService.getScriptProperties();
  var base = props.getProperty('N8N_BASE');
  var key = props.getProperty('N8N_KEY');
  if (!base || !key) return { ok: false, message: '請先在指令碼屬性設定 N8N_BASE 和 N8N_KEY' };

  var res;
  try {
    res = UrlFetchApp.fetch(base.replace(/\/+$/, '') + '/webhook/' + job, {
      method: 'post',
      contentType: 'application/json',
      headers: { 'X-Lumi-Key': key, 'ngrok-skip-browser-warning': '1' },
      payload: JSON.stringify({ source: 'apps-script', user: Session.getActiveUser().getEmail() || '' }),
      muteHttpExceptions: true
    });
  } catch (e) {
    return { ok: false, message: '五樓電腦連不到：請確認 5 樓電腦、n8n、ngrok 都有開。（' + e.message + '）' };
  }

  var code = res.getResponseCode();
  var body = res.getContentText().slice(0, 2000);
  var name = REMOTE_JOBS[job];
  var offline = '五樓電腦連不到（' + code + '）：請確認 5 樓電腦、n8n、ngrok 都有開。';
  if (code === 200) return { ok: true, message: '已送出「' + name + '」，五樓電腦執行中。跑完（約幾分鐘）後按「🔄 立即更新」看新結果。' };
  // ngrok 沒開或 n8n 沒開時，ngrok 自己回錯誤頁（含 ERR_NGROK），不是 n8n 回的
  if (/ERR_NGROK|ngrok/i.test(body) && !/webhook/i.test(body)) return { ok: false, message: offline };
  if (code === 401 || code === 403) return { ok: false, message: '金鑰不對（' + code + '），請檢查 N8N_KEY。' };
  if (code === 404) return { ok: false, message: '五樓電腦有開，但找不到「' + name + '」（404）：n8n 上這支流程沒設 Active，或還沒加遠端觸發節點。' };
  return { ok: false, message: offline };
}

function remoteAddMenu_() {
  SpreadsheetApp.getUi().createMenu('lumi 遠端執行')
    .addItem(REMOTE_JOBS['lumi-00'], 'remoteRun00')
    .addSeparator()
    .addItem(REMOTE_JOBS['lumi-01'], 'remoteRun01')
    .addItem(REMOTE_JOBS['lumi-02'], 'remoteRun02')
    .addItem(REMOTE_JOBS['lumi-03'], 'remoteRun03')
    .addItem(REMOTE_JOBS['lumi-04'], 'remoteRun04')
    .addItem(REMOTE_JOBS['lumi-05'], 'remoteRun05')
    .addItem(REMOTE_JOBS['lumi-06'], 'remoteRun06')
    .addSeparator()
    .addItem(REMOTE_JOBS['lumi-weekly'], 'remoteRunWeekly')
    .addItem(REMOTE_JOBS['lumi-coupon'], 'remoteRunCoupon')
    .addToUi();
}

function remoteRunFromMenu_(job) {
  var ui = SpreadsheetApp.getUi();
  if (/weekly|coupon|06/.test(job) &&
      ui.alert('「' + REMOTE_JOBS[job] + '」會寄信或推 LINE 給主管，確定要執行？', ui.ButtonSet.YES_NO) !== ui.Button.YES) return;
  var r = webRunN8n(job);
  ui.alert((r.ok ? '✅ ' : '❌ ') + r.message);
}

// 選單只能綁不帶參數的函式名稱
function remoteRun00() { remoteRunFromMenu_('lumi-00'); }
function remoteRun01() { remoteRunFromMenu_('lumi-01'); }
function remoteRun02() { remoteRunFromMenu_('lumi-02'); }
function remoteRun03() { remoteRunFromMenu_('lumi-03'); }
function remoteRun04() { remoteRunFromMenu_('lumi-04'); }
function remoteRun05() { remoteRunFromMenu_('lumi-05'); }
function remoteRun06() { remoteRunFromMenu_('lumi-06'); }
function remoteRunWeekly() { remoteRunFromMenu_('lumi-weekly'); }
function remoteRunCoupon() { remoteRunFromMenu_('lumi-coupon'); }
