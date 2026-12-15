/**
 * lumi 活動儀表板（Google 試算表 Apps Script）
 * 選單「lumi → 更新儀表板」；打開檔案時自動更新；切到「儀表板」分頁時自動更新（2 分鐘內最多一次）。
 * 只新增／改寫「儀表板」「投廣週報」「優惠規劃（參考）」「儀表板設定」分頁，不動「活動主檔」的欄位（n8n lumi 06 照常運作）。
 * 規則編號見解題計畫書第二節 R01–R38。
 */
var DASH = '儀表板', MASTER = '活動主檔', WEEK = '投廣週報', PLAN = '優惠規劃（參考）', SET = '儀表板設定';
var W = 10; // 儀表板欄數

// 「優惠規劃（參考）」改讀 GitHub 上 coupon_gen.py 產出的規劃表更新檔，訂單使用次數由 data/ 的官網訂單匯出計算（B-9，見 syncPlanFromGithub_）。
// 投廣週報已改讀 GitHub 上 Python 產出的 xlsx（見 syncWeekFromGithub_），不再內建。

/* ---------------- 觸發 ---------------- */
function onOpen(e) {
  SpreadsheetApp.getUi().createMenu('lumi')
    .addItem('更新儀表板', 'refreshDashboard')
    .addItem('從 GitHub 更新週報、加碼追蹤與優惠規劃', 'rebuildDataTabs')
    .addToUi();
  remoteAddMenu_();
  try { refresh_(); } catch (err) { console.error(err); }
}

function onSelectionChange(e) {
  try {
    if (!e || !e.range || e.range.getSheet().getName() !== DASH) return;
    var cache = CacheService.getDocumentCache();
    if (cache.get('lumi_dash_recent')) return;           // 2 分鐘內只更新一次
    refresh_();
  } catch (err) { console.error(err); }
}

// 儀表板 B3 的「🔄 立即更新」勾選框
function onEdit(e) {
  try {
    if (!e || !e.range || e.range.getSheet().getName() !== DASH || e.range.getA1Notation() !== 'B3') return;
    if (String(e.value).toUpperCase() !== 'TRUE') return;
    e.range.setValue('更新中…');
    refresh_();
  } catch (err) { console.error(err); }
}

function refreshDashboard() {
  refresh_();
  SpreadsheetApp.getActive().toast('儀表板已更新', 'lumi', 3);
}

function rebuildDataTabs() {
  var ss = SpreadsheetApp.getActive();
  var revision = lumiReplayRevision_(ss);
  if (!revision) syncWeekFromGithub_(true);
  try { syncScaleFromGithub_(true); } catch (err) { console.warn('加碼追蹤同步：' + err.message); }
try { syncPlanFromGithub_(true); } catch (err) { console.warn('優惠規劃同步：' + err.message); }
  refresh_();
  ss.toast(revision ? '已保留 n8n 週報並從 GitHub 更新加碼追蹤與優惠規劃' : '已從 GitHub 更新週報、加碼追蹤與優惠規劃', 'lumi', 3);
}

/* ---------------- 主流程 ---------------- */
function refresh_() {
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(200)) return;                       // 已有另一個更新在跑（例如打開檔案時兩個觸發同時發生）
  try { refreshLocked_(); } finally { lock.releaseLock(); }
}

function refreshLocked_(ss, replayOnly) {
  ss = ss || SpreadsheetApp.getActive();
  writeSeedTabs_(false);
  if (!replayOnly && !lumiReplayRevision_(ss)) {
    try { syncWeekFromGithub_(false); } catch (err) { console.warn('週報同步：' + err.message); }
  }
  try { syncScaleFromGithub_(false); } catch (err) { console.warn('加碼追蹤同步：' + err.message); }
try { syncPlanFromGithub_(false); } catch (err) { console.warn('優惠規劃同步：' + err.message); }
  var cfg = readSettings_(ss);
  var master = readMaster_(ss);
  var plan = readTable_(ss.getSheetByName(PLAN), '編號');
  var week = readWeek_(ss.getSheetByName(WEEK));
  var coupon = readCoupon_(ss);
  var d = new Dash_();
  var today = cfg.today;

  d.title('lumi 活動儀表板', '更新時間 ' + Utilities.formatDate(new Date(), 'Asia/Taipei', 'yyyy-MM-dd HH:mm') +
    '｜以「今天＝' + fmtDate_(today) + '」計算（可在「' + SET + '」分頁修改）｜本頁由程式產生，請勿手動修改');

  sectionKpi_(d, master, week);
  sectionProgress_(d, master, plan, today);
  sectionRisk_(d, master, plan, coupon, cfg);
  sectionWeek_(d, week, today);
  sectionCoupon_(d, coupon, plan);
  var chartData = sectionProfit_(d, week, coupon, plan, cfg);
  chartData.plat = week.platforms.map(function (p) { return [p['平台'], Number(p['ROAS']) || 0, Number((week.overallMap['導購 廣告投資報酬率 ROAS'] || {}).cur) || 0]; });
  var g = function (k) { return week.overallMap[k] || {}; };
  var pm = String(week.period || '').match(/^(\S+)（比較 (\S+)）/);
  chartData.curLabel = pm ? '本週 ' + pm[1] : '本週';
  chartData.prevLabel = pm ? '上週 ' + pm[2] : '上週';
  chartData.week = [
    ['花費（千元）', Math.round((Number(g('導購 花費').cur) || 0) / 1000), Math.round((Number(g('導購 花費').prev) || 0) / 1000)],
    ['購買數', Number(g('導購 購買數').cur) || 0, Number(g('導購 購買數').prev) || 0]
  ];
  d.section('⑦ 圖表', '各平台 ROAS｜本週 vs 上週｜素材淨貢獻排行');
  var anchor = d.rows.length + 1;
  for (var i = 0; i < 34; i++) d.push_([], 'gap');

  d.flush(ss);
  drawCharts_(ss, ss.getSheetByName(DASH), anchor, chartData);
  var cache = CacheService.getDocumentCache();
  if (cache) cache.put('lumi_dash_recent', '1', 120);
}

/* ---------------- ⑦ 圖表 ---------------- */
var CHART = '儀表板圖表資料';
function drawCharts_(ss, sh, row, cd) {
  sh.getCharts().forEach(function (c) { sh.removeChart(c); });
  var ds = ss.getSheetByName(CHART) || ss.insertSheet(CHART);
  ds.clear();
  var a = [['平台', '本週 ROAS', '整體平均 ROAS']].concat(cd.plat);
  var b = [['', cd.curLabel || '本週', cd.prevLabel || '上週']].concat(cd.week);
  var c = [['素材', '估算淨貢獻']].concat(cd.cre);
  ds.getRange(1, 1, a.length, 3).setValues(a);
  ds.getRange(1, 5, b.length, 3).setValues(b);
  ds.getRange(1, 9, c.length, 2).setValues(c);
  if (!ds.isSheetHidden()) ds.hideSheet();
  sh.insertChart(sh.newChart().asComboChart().addRange(ds.getRange(1, 1, a.length, 3))
    .setOption('title', '各平台 ROAS（不含加好友廣告；虛線＝整體平均）')
    .setOption('seriesType', 'bars')
    .setOption('series', { 0: { color: '#1a73e8' }, 1: { type: 'line', color: '#d93025', lineDashStyle: [6, 4] } })
    .setOption('legend', { position: 'bottom' })
    .setOption('width', 560).setOption('height', 300)
    .setNumHeaders(1).setPosition(row, 1, 0, 0).build());
  sh.insertChart(sh.newChart().asColumnChart().addRange(ds.getRange(1, 5, b.length, 3))
    .setOption('title', '本週 vs 上週（導購廣告）')
    .setOption('colors', ['#1a73e8', '#bdc1c6'])
    .setOption('legend', { position: 'bottom' })
    .setOption('width', 520).setOption('height', 300)
    .setNumHeaders(1).setPosition(row, 6, 0, 0).build());
  sh.insertChart(sh.newChart().asBarChart().addRange(ds.getRange(1, 9, c.length, 2))
    .setOption('title', '素材估算淨貢獻：前 5 名與倒數 3 名（R38）')
    .setOption('colors', ['#188038'])
    .setOption('legend', { position: 'none' })
    .setOption('width', 1100).setOption('height', 320)
    .setNumHeaders(1).setPosition(row + 16, 1, 0, 0).build());
}

/* ---------------- ① 主管重點 ---------------- */
function sectionKpi_(d, m, week) {
  d.section('① 主管重點', 'R37｜主管只看重點與建議');
  var st = m.colLetter['審核狀態'], id = m.colLetter['活動編號'], r0 = m.headerRow + 1;
  var src = "'" + MASTER + "'!";
  var g = function (k) { return week.overallMap[k] || {}; };
  var spend = g('導購 花費'), roas = g('導購 廣告投資報酬率 ROAS');
  d.row(['活動數', '待審', '審核通過', '退回', '草稿', '週花費（導購）', '週 ROAS', '上週 ROAS', 'ROAS 變化'], 'label');
  d.row([
    '=COUNTIF(' + src + id + r0 + ':' + id + ',"?*")',
    '=COUNTIF(' + src + st + r0 + ':' + st + ',"待審")',
    '=COUNTIF(' + src + st + r0 + ':' + st + ',"審核通過")',
    '=COUNTIF(' + src + st + r0 + ':' + st + ',"退回")',
    '=COUNTIF(' + src + st + r0 + ':' + st + ',"草稿")',
    num_(spend.cur), num_(roas.cur), num_(roas.prev), roas.chg || ''
  ], 'kpi', { 5: '$#,##0', 6: '0.00', 7: '0.00', 8: '+0.0%;-0.0%' });
  d.note('週報週期 ' + (week.period || '') + '；購買數與購買金額為各平台後台自行回報（R29）');
}

/* ---------------- ② 每檔活動走到哪 ---------------- */
function sectionProgress_(d, m, plan, today) {
  d.section('② 每檔活動走到哪', '逐字稿 11:06｜R05 狀態｜R08 未核准後面鎖住🔒｜R09 規劃表｜R21–R24 素材');
  d.row(['活動', '期間', '送審', '主管審核', '已登記規劃表', '優惠碼', '方圖／直圖', '腳本／短影音', '上線', '成效'], 'label');
  var planIds = {};
  plan.rows.forEach(function (p) { planIds[String(p['編號'])] = true; });
  var stCol = m.colLetter['審核狀態'];
  m.rows.forEach(function (r) {
    var ref = "'" + MASTER + "'!" + stCol + r._row;
    var lock = function (v) { return '=IF(' + ref + '="審核通過","' + String(v).replace(/"/g, '""') + '","🔒")'; };
    var needCode = /結帳輸入|代碼/.test(r['優惠內容'] || '') || (r['優惠碼'] && r['優惠碼'] !== '待確認');
    var code = r['優惠碼'] && r['優惠碼'] !== '待確認' ? '✔ ' + r['優惠碼'] + (r['可否併用'] ? '（併用：' + r['可否併用'] + '）' : '') : (needCode ? '○ 待產碼' : '— 不需碼');
    var files = String(r['素材清單（專案檔名）'] || '');
    var img = (files.indexOf('方圖') >= 0 ? '✔ 方圖' : '○ 方圖') + '／' + (files.indexOf('直圖') >= 0 ? '✔ 直圖' : '○ 直圖');
    var needVideo = String(r['投放平台'] || '').indexOf('短影音') >= 0;
    var video = !needVideo ? '— 不投短影音' : (files.indexOf('短影音') >= 0 ? '✔ 腳本已確認／✔ 影片' : '○ 腳本待確認');
    var s = toDate_(r['開始日']), e = toDate_(r['結束日']);
    var live = !s ? '○' : (today < s ? '○ ' + daysBetween_(today, s) + ' 天後開始' : (e && today > e ? '✔ 已結束' : '▶ 進行中'));
    var perf = r['ROAS'] !== '' && r['ROAS'] != null ? '✔ ROAS ' + r['ROAS'] : (r['廣告花費（NT$）'] ? '✔ 已投放' : '○ 尚無數據');
    var reg = planIds[String(r['活動編號'])] ? '✔' : '○ 未登記';
    d.row([
      r['活動編號'] + ' ' + (r['活動名稱'] || ''),
      fmtMD_(s) + '–' + fmtMD_(e),
      '=IF(OR(' + ref + '="待審",' + ref + '="審核通過",' + ref + '="退回"),"✔ " & ' + "'" + MASTER + "'!" + m.colLetter['送審版本'] + r._row + ',"○ 草稿")',
      '=IF(' + ref + '="審核通過","✔ 通過",IF(' + ref + '="退回","✖ 退回",IF(' + ref + '="待審","⏳ 待審","○ 草稿")))',
      lock(reg), lock(code), lock(img), lock(video), lock(live), lock(perf)
    ], 'status');
  });
  if (!m.rows.length) d.note('活動主檔目前沒有活動');
}

/* ---------------- ③ 風險燈號 ---------------- */
function sectionRisk_(d, m, plan, coupon, cfg) {
  d.section('③ 風險燈號', 'R06／R16 最慘毛利｜R07 疊加｜R13 到期｜R18 異常');
  d.row(['燈號', '類別', '對象', '說明', '', '', '', '', '', '規則'], 'label');
  var today = cfg.today, items = [];
  // 最慘疊加毛利
  m.rows.forEach(function (r) {
    var v = pct_(r['試算最低毛利率']);
    if (v === null) return;
    var light = v < 0 ? '🔴' : (v < cfg.greenMargin ? '🟡' : '🟢');
    items.push([light, '最慘疊加毛利', r['活動編號'] + ' ' + r['活動名稱'],
      '最慘情境毛利率 ' + (v * 100).toFixed(1) + '%' + (light === '🟢' ? '' : light === '🟡' ? '，低於 ' + Math.round(cfg.greenMargin * 100) + '%，需主管確認' : '，會賠錢，不得提出') + '（' + r['審核狀態'] + '）',
      'R06、R16']);
  });
  // 時間重疊（會疊加）
  var cands = m.rows.filter(function (r) { return r['審核狀態'] === '審核通過' || r['審核狀態'] === '待審'; });
  var autoTypes = /全館折扣|課程折扣|滿額折|組合價|贈品|購物金/;
  var others = plan.rows.filter(function (p) {
    var e = toDate_(p['結束日']);
    var s = toDate_(p['開始日']);
    var standing = s && e && daysBetween_(s, e) > 90;   // 常態優惠（LINE 好友禮等）全期都在，不逐一列出
    return p['審核狀態'] === '審核通過' && e && e >= today && String(p['編號']).indexOf('D') !== 0 && autoTypes.test(p['優惠類型']) && !standing;
  });
  var standingNames = plan.rows.filter(function (p) {
    var s = toDate_(p['開始日']), e = toDate_(p['結束日']);
    return p['審核狀態'] === '審核通過' && s && e && e >= today && daysBetween_(s, e) > 90;
  }).map(function (p) { return p['優惠名稱']; });
  cands.forEach(function (a, i) {
    var as = toDate_(a['開始日']), ae = toDate_(a['結束日']);
    if (!as || !ae) return;
    cands.slice(i + 1).forEach(function (b) {
      if (overlap_(as, ae, toDate_(b['開始日']), toDate_(b['結束日'])))
        items.push(['🟡', '時間重疊會疊加', a['活動編號'] + ' × ' + b['活動編號'], a['活動名稱'] + ' 與 ' + b['活動名稱'] + ' 日期重疊，自動折扣預設可疊加', 'R07']);
    });
    others.forEach(function (p) {
      if (overlap_(as, ae, toDate_(p['開始日']), toDate_(p['結束日'])))
        items.push(['🟡', '時間重疊會疊加', a['活動編號'] + ' × ' + p['編號'], a['活動名稱'] + ' 與既有「' + p['優惠名稱'] + '」（' + fmtMD_(toDate_(p['開始日'])) + '–' + fmtMD_(toDate_(p['結束日'])) + '）重疊，確認最慘疊加毛利', 'R07']);
    });
  });
  // 碼即將到期／零使用
  plan.rows.forEach(function (p) {
    if (p['需優惠碼'] !== '是' || !p['代碼／前綴']) return;
    var s = toDate_(p['開始日']), e = toDate_(p['結束日']);
    if (!e || e < today) return;
    var left = daysBetween_(today, e);
    if (s && s <= today && left <= cfg.expiryDays)
      items.push(['🟡', '碼即將到期', p['代碼／前綴'], '剩 ' + left + ' 天（' + fmtDate_(e) + ' 到期），確認後台到期時間與活動結束日一致', 'R13']);
    var uses = p['訂單使用次數'];
    if (s && s <= today && uses !== '' && Number(uses) === 0 && daysBetween_(s, today) >= 7)
      items.push(['🔴', '碼零使用', p['代碼／前綴'] + '（' + p['編號'] + ' ' + p['優惠名稱'] + '）', fmtDate_(s) + ' 起生效已 ' + daysBetween_(s, today) + ' 天，訂單（' + (p['統計期間'] || '') + '）中 0 次使用；先確認碼是否已貼進官網後台', 'R17、R18']);
  });
  // 優惠碼成效異常
  coupon.anomalies.forEach(function (a) { items.push(['🔴', '碼使用異常', a.code, a.text, 'R18']); });

  if (!items.length) d.note('目前沒有風險提醒 🟢');
  var order = { '🔴': 0, '🟡': 1, '🟢': 2 };
  items.sort(function (x, y) { return order[x[0]] - order[y[0]]; });
  items.forEach(function (it) { d.row([it[0], it[1], it[2], it[3], '', '', '', '', '', it[4]], 'risk', null, { mergeFrom: 3, mergeTo: 8 }); });
  if (standingNames.length) d.note('常態優惠（' + standingNames.join('、') + '）全期間都可能與任何活動疊加，已計入提案的最慘疊加毛利，不逐一列出（R07）');
}

/* ---------------- ④ 投廣週報摘要 ---------------- */
// 順序照逐字稿 7:19：整體 → 各平台比較與預算挪移 → 本週新投放與需觀察 → 調整建議；另附本週一到今天參考（6:47）
function sectionWeek_(d, week, today) {
  d.section('④ 投廣週報摘要 ' + (week.period || ''), 'R26–R37｜詳見「' + WEEK + '」分頁');
  if (!week.overall.length) { d.note('找不到「' + WEEK + '」分頁資料'); return; }
  var g = function (k) { return week.overallMap[k] || {}; };
  var allRoas = Number(g('導購 廣告投資報酬率 ROAS').cur) || 0;
  var MIN_BUY = 50; // 加碼門檻：本週購買 ≥ 50 筆（逐字稿 8:45，R32）
  var allCpa = Number(g('導購 每筆購買成本 CPA').cur) || 0;
  var plats = week.platforms.slice().sort(function (a, b) { return (Number(b['ROAS']) || 0) - (Number(a['ROAS']) || 0); });
  // 加碼條件只照逐字稿 8:45：CPA 低於整體、ROAS 高於整體、本週購買 ≥ 50 筆
  var cpaOk = function (p) { var c = Number(p['CPA']) || 0; return c > 0 && allCpa > 0 && c < allCpa; };
  var roasOk = function (p) { return (Number(p['ROAS']) || 0) > allRoas; };
  var meets = function (p) { return cpaOk(p) && roasOk(p) && (Number(p['購買數']) || 0) >= MIN_BUY; };
  // 挪出預算：逐字稿 7:19、7:50 要求要有建議但沒給標準，ROAS < 1 為 AI 建議門檻（行銷可調整）
  var weak = function (p) { return (Number(p['ROAS']) || 0) < 1; };
  var verdictOf = function (p) {
    if (weak(p)) return '挪出預算：ROAS < 1（AI 建議門檻）';
    if (meets(p)) return '加碼：符合加碼條件';
    if (cpaOk(p) && roasOk(p)) return '維持：購買未達 ' + MIN_BUY + ' 筆';
    if (!cpaOk(p) && !roasOk(p)) return '維持：CPA、ROAS 都不如整體';
    return '維持：' + (cpaOk(p) ? 'ROAS 低於整體' : 'CPA 高於整體');
  };
  d.row(['整體（導購）', '本週', '上週', '變化', '平台', '花費', '購買數', 'CPA', 'ROAS', '判讀'], 'label');
  var keys = ['導購 花費', '導購 購買數', '導購 每筆購買成本 CPA', '導購 廣告投資報酬率 ROAS', '導購 點擊率 CTR'];
  var fm = { '導購 花費': '$#,##0', '導購 購買數': '#,##0', '導購 每筆購買成本 CPA': '$#,##0', '導購 廣告投資報酬率 ROAS': '0.00' };
  var n = Math.max(keys.length, plats.length);
  for (var i = 0; i < n; i++) {
    var k = keys[i], o = k ? g(k) : null, p = plats[i];
    var f = {};
    if (k) { f[1] = fm[k] || '0.00%'; f[2] = fm[k] || '0.00%'; f[3] = '+0.0%;-0.0%'; }
    f[5] = '$#,##0'; f[6] = '#,##0'; f[7] = '$#,##0'; f[8] = '0.00';
    d.row([k ? k.replace('導購 ', '') : '', o ? num_(o.cur) : '', o ? num_(o.prev) : '', o ? o.chg : '',
      p ? p['平台'] : '', p ? p['花費'] : '', p ? p['購買數'] : '', p ? p['CPA'] : '', p ? p['ROAS'] : '', p ? verdictOf(p) : ''], 'plain', f);
  }
  // 下週預算建議（逐字稿 7:19「下週預算要不要在平台之間挪」；加碼做法照 8:45）
  var outs = plats.filter(weak), ups = plats.filter(meets);
  var outTxt = outs.map(function (p) { return p['平台'] + '（ROAS ' + (Number(p['ROAS']) || 0).toFixed(2) + ' < 1，AI 建議門檻）'; }).join('、');
  var upNames = ups.map(function (p) { return p['平台']; }).join('、');
  var move;
  if (outs.length && ups.length) move = '下週預算建議：' + outTxt + ' → ' + upNames + '（符合加碼條件，可小幅加碼 10–15%）';
  else if (ups.length) move = '下週預算建議：沒有 ROAS < 1 的平台，不挪出預算；' + upNames + ' 符合加碼條件，可小幅加碼 10–15%';
  else if (outs.length) move = '下週預算建議：' + outTxt + ' 建議挪出預算；沒有平台符合加碼條件，暫不加碼';
  else move = '下週預算建議：沒有平台需要挪出預算，也沒有平台符合加碼條件，各平台維持';
  d.note(move + '。');
  // 本週新投放與需觀察（逐字稿 7:19、8:27）
  d.row(['本週新投放與需觀察（不與上週比較，R30、R31）', '', '', '', '', '', '', '', '', ''], 'sub');
  var fresh = week.detail.filter(function (r) { return r['標籤'] === '新投放' || r['標籤'] === '需觀察'; });
  // 規則依標籤分組寫一次；每支只寫自己的備註（用數據算，不另加規則）
  var FRESH_RULE = {
    '需觀察': '新素材花費 ≥ $1,000 仍 0 購買，不代表素材有問題（R31）。下次檢視仍 0 購買 → 先暫停測試（AI 建議）。已有購買 → 改用加碼條件評估（R32）。',
    '新投放': '上週沒投，不與上週比較（R30）。花費達 $1,000 仍 0 購買 → 列需觀察（R31）。ROAS < 1 → 列暫停候選（AI 建議）。符合加碼條件 → 列加碼候選（R32）。'
  };
  var freshNote = function (r) {
    var co = r['開始結帳'], buy = Number(r['購買數']) || 0, ro = Number(r['ROAS']) || 0, cp = Number(r['CPA']) || 0;
    if (r['標籤'] === '需觀察') {
      if (co === '' || co === null || co === undefined || isNaN(Number(co))) return '此平台沒有加購、結帳數據，無法判斷卡在哪一步（R27）';
      return Number(co) > 0 ? '有 ' + Number(co) + ' 次開始結帳卻 0 購買，先檢查追蹤設定與優惠碼' : '0 次開始結帳';
    }
    var c = cp > 0 && allCpa > 0 && cp < allCpa, o = ro > allRoas;
    if (ro < 1) return 'ROAS ' + ro.toFixed(2) + ' < 1，下週列暫停候選（AI 建議）';
    if (c && o && buy >= MIN_BUY) return 'CPA、ROAS 都優於整體且購買 ' + buy + ' 筆 ≥ ' + MIN_BUY + '，下週可列加碼候選（R32）';
    if (c && o) return 'CPA $' + fmtNum_(Math.round(cp)) + '、ROAS ' + ro.toFixed(2) + ' 都優於整體，但購買 ' + buy + ' 筆未達 ' + MIN_BUY + ' 筆，暫不加碼（R32）';
    return (c ? 'ROAS 低於整體' : o ? 'CPA 高於整體' : 'CPA、ROAS 未優於整體') + '，未達加碼條件，先維持（R32）';
  };
  if (fresh.length) {
    d.row(['平台', '素材', '備註', '', '', '', '', '花費', '購買數', 'ROAS'], 'label');
    ['需觀察', '新投放'].forEach(function (tag) {
      var g = fresh.filter(function (r) { return r['標籤'] === tag; });
      if (!g.length) return;
      d.row([(tag === '需觀察' ? '👀 需觀察' : '🆕 新投放') + ' ' + g.length + ' 支', FRESH_RULE[tag], '', '', '', '', '', '', '', ''], 'sub', null, { mergeFrom: 1, mergeTo: 9 });
      g.forEach(function (r) {
        d.row([r['平台'], r['素材'], freshNote(r), '', '', '', '', r['花費'], r['購買數'], r['ROAS']],
          'risk', { 7: '$#,##0', 8: '#,##0', 9: '0.00' }, { mergeFrom: 2, mergeTo: 6 });
      });
    });
  } else {
    d.note('本週沒有新投放的素材');
  }
  // 調整建議（只列加碼、暫停；需觀察已在上面獨立列出）
  d.row(['本週調整建議（加碼＋暫停合計 ≤ 3 支：AI 建議；R34 只說不要一次調太多）', '', '', '', '', '', '', '', '', ''], 'sub');
  d.row(['建議', '平台', '素材', '數據依據與停止／回復條件', '', '', '', '', '', '規則'], 'label');
  var acts = week.detail.filter(function (r) { return r['建議'] === '加碼' || r['建議'] === '暫停'; });
  acts.forEach(function (r) {
    var tag = r['建議'] === '加碼' ? '⬆ 加碼' : '⏸ 暫停';
    d.row([tag, r['平台'], r['素材'], r['數據依據與條件'], '', '', '', '', '', r['建議'] === '加碼' ? 'R32、R33' : 'R28、R34'], 'risk', null, { mergeFrom: 3, mergeTo: 8 });
  });
  var friends = week.detail.filter(function (r) { return Number(r['好友加入數']) > 0; });
  friends.forEach(function (r) {
    d.row(['👥 加好友廣告另計', r['平台'], r['素材'], '花費 $' + fmtNum_(r['花費']) + '、好友加入 ' + r['好友加入數'] + ' 人、每位好友 $' + fmtNum_(Math.round(r['花費'] / r['好友加入數'])) + '；看好友數，不用購買判斷，不算進整體平均', '', '', '', '', '', 'R35'], 'risk', null, { mergeFrom: 3, mergeTo: 8 });
  });
  // 建議新增素材與測試方向（逐字稿 7:50「也要建議要不要新增素材、要測什麼」）
  if (week.suggest && week.suggest.length) {
    d.row(['建議新增素材與測試方向（R28，AI 初稿，行銷看過再改）', '', '', '', '', '', '', '', '', ''], 'sub');
    d.row(['類別', '建議內容', '', '', '', '', '', '', '', '規則'], 'label');
    week.suggest.forEach(function (s) {
      d.row(['💡 新增素材', String(s['建議'] || '').replace(/^\s*・\s*/, ''), '', '', '', '', '', '', '', 'R28'], 'risk', null, { mergeFrom: 1, mergeTo: 8 });
    });
  }
  // 本週一到今天參考（逐字稿 6:47：附上當作決策參考，不跟上週比）
  if (week.ref && week.ref.length && today) {
    var mon = new Date(today.getFullYear(), today.getMonth(), today.getDate());
    mon.setDate(mon.getDate() - ((mon.getDay() + 6) % 7));
    d.row(['本週一到今天（' + fmtMD_(mon) + '–' + fmtMD_(today) + '）參考數字，不與上週比較（R26）', '', '', '', '', '', '', '', '', ''], 'sub');
    d.row(['平台', '花費', '購買數', 'CPA', 'ROAS', '', '', '', '', ''], 'label');
    var rf = { 1: '$#,##0', 2: '#,##0', 3: '$#,##0', 4: '0.00' };
    var tS = 0, tB = 0, tR = 0;
    week.ref.forEach(function (p) {
      var s = Number(p['花費']) || 0, b = Number(p['購買數']) || 0, rv = Number(p['購買金額']) || 0;
      tS += s; tB += b; tR += rv;
      d.row([p['平台'], s, b, p['CPA'], p['ROAS'], '', '', '', '', ''], 'plain', rf);
    });
    d.row(['合計', tS, tB, tB ? Math.round(tS / tB) : '', tS ? Math.round(tR / tS * 100) / 100 : '', '', '', '', '', ''], 'plain', rf);
  }
  d.note('購買數與購買金額為各平台後台自行回報（R29）。完整明細給行銷看，見「' + WEEK + '」分頁（R37）');
}

/* ---------------- ⑤ 優惠碼成效 ---------------- */
// 逐字稿 5:29：每個碼用了幾次、帶來多少業績、扣掉折扣跟成本還賺多少；KOC 碼算分潤
function sectionCoupon_(d, coupon, plan) {
  d.section('⑤ 上月優惠碼成效' + (coupon.sheetName ? '（' + coupon.sheetName + '）' : ''), 'R11 一碼一活動｜R15 對帳｜R18 次數業績毛利｜R19 KOC 分潤');
  if (!coupon.rows.length) { d.note('找不到優惠碼成效分頁'); return; }
  d.row(['優惠碼', '對應活動', '使用／完成（取消／退貨）', '業績（實付）', '碼折抵', '商品成本', 'KOC 分潤', '扣分潤後毛利', '毛利率', '異常'], 'label');
  var byCode = {};
  plan.rows.forEach(function (p) { if (p['代碼／前綴']) byCode[p['代碼／前綴']] = p; });
  coupon.rows.forEach(function (c) {
    var p = byCode[c.code];
    var anom = coupon.anomalies.filter(function (a) { return a.code === c.code; }).length;
    var cnt = (Number(c.used) || 0) + '／' + (Number(c.done) || 0) + '（' + (Number(c.cancel) || 0) + '／' + (Number(c.ret) || 0) + '）';
    d.row([c.code, p ? p['編號'] + ' ' + p['優惠名稱'] : '（規劃表查無此碼）', cnt, c.revenue, c.disc, c.cost, c.koc, c.net,
      c.revenue ? c.net / c.revenue : '', anom ? '🔴 ' + anom + ' 筆' : '—'],
      'plain', { 3: '$#,##0', 4: '$#,##0', 5: '$#,##0', 6: '$#,##0', 7: '$#,##0', 8: '0.0%' });
  });
  d.note('業績、折抵、成本、分潤與毛利只計「已完成」訂單；KOC 分潤＝完成訂單實付 × 10%，取消、退貨不算（R18、R19）');
}

/* ---------------- ⑥ 什麼真的有賺 ---------------- */
function sectionProfit_(d, week, coupon, plan, cfg) {
  d.section('⑥ 什麼真的有賺（月底回饋下月提案）', 'R38｜估算值，月底以實際訂單毛利更新');
  d.row(['排名', '素材（平台）', '花費', '購買金額', 'ROAS', '估算淨貢獻', '', '優惠碼／活動類型', '扣分潤後毛利率', '扣分潤後毛利'], 'label');
  var cre = week.detail.filter(function (r) { return !(Number(r['好友加入數']) > 0) && r['花費']; }).map(function (r) {
    return { name: r['素材'] + '（' + r['平台'] + '）', spend: r['花費'], rev: r['購買金額'] || 0, roas: r['ROAS'], net: (r['購買金額'] || 0) * cfg.avgMargin - r['花費'] };
  }).sort(function (a, b) { return b.net - a.net; });
  var top = cre.slice(0, 5), bottom = cre.slice(-3).reverse();
  var byCode = {};
  plan.rows.forEach(function (p) { if (p['代碼／前綴']) byCode[p['代碼／前綴']] = p; });
  var cp = coupon.rows.map(function (c) {
    var p = byCode[c.code];
    return { name: c.code + '（' + (p ? p['優惠類型'] : '—') + '）', rate: c.revenue ? c.net / c.revenue : 0, net: c.net };
  }).sort(function (a, b) { return b.rate - a.rate; });
  var lines = top.map(function (x, i) { return ['🏆 ' + (i + 1), x]; }).concat(bottom.map(function (x, i) { return ['⚠ 倒數 ' + (i + 1), x]; }));
  var n = Math.max(lines.length, cp.length);
  for (var i = 0; i < n; i++) {
    var l = lines[i], c = cp[i];
    d.row([l ? l[0] : '', l ? l[1].name : '', l ? l[1].spend : '', l ? l[1].rev : '', l ? l[1].roas : '', l ? Math.round(l[1].net) : '', '',
      c ? c.name : '', c ? c.rate : '', c ? c.net : ''], 'plain', { 2: '$#,##0', 3: '$#,##0', 4: '0.00', 5: '$#,##0', 8: '0.0%', 9: '$#,##0' });
  }
  d.note('估算淨貢獻＝購買金額 × 平均商品毛利率 ' + (Math.round(cfg.avgMargin * 1000) / 10) + '%（「' + SET + '」可改）− 廣告花費；給下月提案引擎參考（R38）');
  return { cre: top.concat(bottom.slice().reverse()).map(function (x) { return [x.name, Math.round(x.net)]; }) };
}

/* ---------------- 讀資料 ---------------- */
function readSettings_(ss) {
  var sh = ss.getSheetByName(SET);
  var map = {};
  if (sh) sh.getDataRange().getValues().forEach(function (r) { if (r[0]) map[String(r[0]).trim()] = r[1]; });
  var t = map['今天（空白＝實際日期）'];
  var today = t instanceof Date ? t : (t ? new Date(t) : new Date());
  today = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  return {
    today: today,
    greenMargin: pct_(map['最慘毛利綠燈門檻']) !== null ? pct_(map['最慘毛利綠燈門檻']) : 0.3,
    avgMargin: pct_(map['平均商品毛利率（估算用）']) !== null ? pct_(map['平均商品毛利率（估算用）']) : 0.626,
    expiryDays: Number(map['碼到期提醒天數']) || 3
  };
}

function readMaster_(ss) {
  var sh = ss.getSheetByName(MASTER) || ss.getSheets()[0];
  var v = sh.getDataRange().getValues();
  var h = -1;
  for (var i = 0; i < Math.min(v.length, 20); i++) if (v[i].some(function (c) { return String(c).trim() === '活動編號'; })) { h = i; break; }
  var res = { rows: [], colLetter: {}, headerRow: h + 1 };
  if (h < 0) return res;
  var head = v[h].map(function (c) { return String(c).trim(); });
  head.forEach(function (name, j) { if (name) res.colLetter[name] = colLetter_(j + 1); });
  if (!res.colLetter['LINE 審核人'] && res.colLetter['Teams 審核人']) res.colLetter['LINE 審核人'] = res.colLetter['Teams 審核人'];
  for (var r = h + 1; r < v.length; r++) {
    var id = String(v[r][head.indexOf('活動編號')] || '').trim();
    if (!id) continue;
    var o = { _row: r + 1 };
    head.forEach(function (name, j) { if (name) o[name] = v[r][j]; });
    res.rows.push(o);
  }
  return res;
}

function readTable_(sh, firstHeader) {
  var res = { rows: [] };
  if (!sh) return res;
  var v = sh.getDataRange().getValues();
  var h = -1;
  for (var i = 0; i < v.length; i++) if (String(v[i][0]).trim() === firstHeader) { h = i; break; }
  if (h < 0) return res;
  var head = v[h].map(function (c) { return String(c).trim(); });
  for (var r = h + 1; r < v.length && String(v[r][0]).trim() !== ''; r++) {
    var o = {};
    head.forEach(function (name, j) { if (name) o[name] = v[r][j]; });
    res.rows.push(o);
  }
  return res;
}

function readWeek_(sh) {
  var res = { overall: [], overallMap: {}, platforms: [], detail: [], period: '' };
  if (!sh) return res;
  var v = sh.getDataRange().getValues();
  var block = function (title) {
    var out = [];
    for (var i = 0; i < v.length; i++) if (String(v[i][0]).trim() === title) {
      var head = v[i + 1].map(function (c) { return String(c).trim(); });
      for (var r = i + 2; r < v.length && String(v[r][0]).trim() !== ''; r++) {
        var o = {};
        head.forEach(function (name, j) { if (name) o[name] = v[r][j]; });
        out.push(o);
      }
      break;
    }
    return out;
  };
  res.period = String(v[0][0] || '').replace('投廣週報', '').trim();
  res.overall = block('【整體】');
  res.overall.forEach(function (o) {
    var keys = Object.keys(o);
    res.overallMap[o['指標']] = { cur: o[keys[1]], prev: o[keys[2]], chg: o['變化'] };
  });
  res.platforms = block('【各平台】');
  res.detail = block('【素材明細】');
  res.ref = block('【本週至今參考（不比較）】');
  res.suggest = block('【新增素材建議】'); // R28 建議新增素材、要測什麼 // 本週一到今天參考（R26）
  return res;
}

function readCoupon_(ss) {
  var res = { rows: [], anomalies: [], sheetName: '' };
  var sh = ss.getSheets().filter(function (s) { return s.getName().indexOf('優惠碼成效') >= 0; })[0];
  if (!sh) return res;
  res.sheetName = sh.getName();
  var v = sh.getDataRange().getValues();
  var h = -1;
  for (var i = 0; i < v.length; i++) if (String(v[i][0]).trim() === '優惠碼') { h = i; break; }
  if (h < 0) return res;
  var head = v[h].map(function (c) { return String(c).trim(); });
  var col = function (names) { for (var k = 0; k < names.length; k++) { var j = head.indexOf(names[k]); if (j >= 0) return j; } return -1; };
  var cUsed = col(['使用訂單數', '使用次數']), cDone = col(['完成訂單數', '完成訂單']), cCancel = col(['取消訂單數', '取消']),
    cRet = col(['退貨訂單數', '退貨']), cRev = col(['業績（實付）', '業績（完成實付）']), cKoc = col(['KOC 分潤']),
    cNet = col(['扣分潤後毛利', '淨毛利']), cDisc = col(['碼折抵', '折抵']), cCost = col(['商品成本', '成本']);
  for (var r = h + 1; r < v.length; r++) {
    var code = String(v[r][0]).trim();
    if (!code || code === '合計' || code.indexOf('lumi') !== 0) { if (!code || code === '合計') break; continue; }
    res.rows.push({ code: code, used: v[r][cUsed], done: v[r][cDone], cancel: cCancel >= 0 ? v[r][cCancel] : '', ret: cRet >= 0 ? v[r][cRet] : '',
      revenue: Number(v[r][cRev]) || 0, koc: Number(v[r][cKoc]) || 0, net: Number(v[r][cNet]) || 0,
 disc: cDisc >= 0 ? Number(v[r][cDisc]) || 0 : '', cost: cCost >= 0 ? Number(v[r][cCost]) || 0 : '' });
  }
  v.forEach(function (row) {
    row.forEach(function (c) {
      var s = String(c);
      if (s.indexOf('異常') >= 0 && s.length > 6) {
        var codeHit = res.rows.filter(function (x) { return s.indexOf(x.code) >= 0; })[0] ||
          res.rows.filter(function (x) { var k = x.code.replace(/^lumi/, ''); return k && s.indexOf(k) >= 0; })[0]; // 說明只寫「生日禮碼」也對得上 lumi生日禮（R18）
        var m = s.match(/(lumi[^\s，,（(、]+)/);
        res.anomalies.push({ code: codeHit ? codeHit.code : (m ? m[1] : '—'), text: s.replace(/^異常提醒[:：]\s*/, '') });
      }
    });
  });
  return res;
}

/* ---------------- 建立資料分頁 ---------------- */
function writeSeedTabs_(force) {
  var ss = SpreadsheetApp.getActive();
  if (!ss.getSheetByName(SET)) {
    var s = ss.insertSheet(SET);
    s.getRange(1, 1, 6, 3).setValues([
      ['項目', '值', '說明'],
      ['今天（空白＝實際日期）', '2026-11-27', '題目設定今天＝2026-11-27；正式使用時清空，改用實際日期'],
      ['最慘毛利綠燈門檻', 0.3, '≥ 門檻綠燈、0～門檻黃燈、< 0 紅燈（R06、R16）。依據：被主管退回的 P2623 全館滿 $3,000 折 $400，與聖誕任 3 件 7 折疊加後最慘毛利率僅 17.5%（12/20 買 4 瓶玻尿酸精華，實付 $1,600、毛利 $280）；綠燈線訂 30%，高於被退回案。商品原價毛利率 56%–78%。'],
      ['碼到期提醒天數', 3, '碼到期前幾天開始提醒（R13）'],
      ['平均商品毛利率（估算用）', 0.626, '⑥ 估算素材淨貢獻用；62.6%＝10/1–11/27 已完成訂單實際毛利率（實付 − 商品成本）÷ 實付（R38）'],
      ['', '', '改完這裡的值後，按「lumi → 更新儀表板」']
    ]);
    s.getRange('B2').setNumberFormat('@');
    s.getRange('B3').setNumberFormat('0%'); s.getRange('B5').setNumberFormat('0%');
    s.getRange('A1:C1').setFontWeight('bold').setBackground('#e8eaed');
    s.autoResizeColumns(1, 3);
  }
  // 投廣週報改由 syncWeekFromGithub_() 從 GitHub 讀 Python 產出（B-8）
  // 優惠規劃（參考）改由 syncPlanFromGithub_() 從 GitHub 讀（B-9）
}

/* ---------------- 投廣週報：讀 GitHub 上 Python 產出的 xlsx（B-8） ---------------- */
var GH_RAW = 'https://raw.githubusercontent.com/Linnnj1207/ecommerce-campaign-automation/main/outputs/';
var WEEK_SYNC_SEC = 600; // 10 分鐘內不重複下載

/** 報告週期＝「今天」的上一週週一～週日（逐字稿 6:47），對應 Python 檔名 投廣週報_<週一>_<週日>.xlsx */
function weekFileName_(today) {
  var mon = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  mon.setDate(mon.getDate() - ((mon.getDay() + 6) % 7) - 7);
  var sun = new Date(mon.getFullYear(), mon.getMonth(), mon.getDate() + 6);
  return '投廣週報_' + fmtDate_(mon) + '_' + fmtDate_(sun) + '.xlsx';
}

/** 下載 GitHub 上的週報 xlsx，照原本格式寫進「投廣週報」分頁；儀表板與網頁都讀這個分頁 */
function syncWeekFromGithub_(force) {
  var cache = CacheService.getDocumentCache();
  if (!force && cache.get('lumi_week_sync')) return;
  var ss = SpreadsheetApp.getActive();
  var name = weekFileName_(readSettings_(ss).today);
  var res = UrlFetchApp.fetch(GH_RAW + encodeURIComponent(name), { muteHttpExceptions: true });
  if (res.getResponseCode() !== 200) throw new Error('GitHub 找不到 ' + name + '（' + res.getResponseCode() + '），沿用分頁現有資料');
  var book = readXlsx_(res.getBlob());
  ['整體', '各平台', '素材明細'].forEach(function (n) { if (!book[n] || book[n].length < 2) throw new Error(name + ' 缺少工作表：' + n); });
  var head = book['整體'][0];
  var cur = String(head[1] || '').replace(/^本週\s*/, ''), prev = String(head[2] || '').replace(/^上週\s*/, '');
  var blocks = [['投廣週報 ' + cur + '（比較 ' + prev + '）'],
    ['資料來源：GitHub outputs/' + name + '（Python 週報，' + Utilities.formatDate(new Date(), 'Asia/Taipei', 'yyyy-MM-dd HH:mm') + ' 讀入）；購買數與購買金額為各平台後台自行回報（R29）'], []];
  var add = function (title, table) { if (!table || !table.length) return; blocks.push([title]); table.forEach(function (r) { blocks.push(r); }); blocks.push([]); };
  add('【整體】', book['整體']);
  add('【各平台】', book['各平台']);
  add('【素材明細】', book['素材明細']);
  add('【本週至今參考（不比較）】', book['本週至今參考']);
  var sug = suggestLines_(book['主管摘要'] || []);
  if (sug.length) add('【新增素材建議】', [['建議']].concat(sug.map(function (s) { return [s]; })));
  add('【資料說明】', book['資料說明']);
  var width = Math.max.apply(null, blocks.map(function (r) { return r.length; }));
  var grid = blocks.map(function (r) { var x = r.slice(); while (x.length < width) x.push(''); return x; });
  var w = ss.getSheetByName(WEEK) || ss.insertSheet(WEEK);
  w.clear();
  w.getRange(1, 1, grid.length, width).setValues(grid);
  w.getRange(1, 1).setFontSize(14).setFontWeight('bold');
  for (var i = 0; i < grid.length; i++) if (/^【/.test(String(grid[i][0]))) {
    w.getRange(i + 1, 1).setFontWeight('bold').setFontColor('#1a73e8');
    w.getRange(i + 2, 1, 1, width).setFontWeight('bold').setBackground('#e8eaed');
  }
  cache.put('lumi_week_sync', '1', WEEK_SYNC_SEC);
}

/* ---------------- 優惠規劃（參考）：讀 GitHub 規劃表更新檔＋訂單匯出算使用次數（B-9） ---------------- */
var PLAN_FILE = '2026年優惠規劃_更新.xlsx'; // coupon_gen.py 產出（含已核准的 12 月新檔期）
var GH_DATA_RAW = 'https://raw.githubusercontent.com/Linnnj1207/ecommerce-campaign-automation/main/data/';
var GH_DATA_API = 'https://api.github.com/repos/Linnnj1207/ecommerce-campaign-automation/contents/data';
var ORDER_DEFAULT = '官網訂單匯出_20261001-20261127.csv';

/** GitHub data/ 裡最新的官網訂單匯出（依檔名的結束日）；查不到就用預設檔名 */
function latestOrderFile_() {
try {
var r = UrlFetchApp.fetch(GH_DATA_API, { muteHttpExceptions: true, headers: { 'User-Agent': 'lumi-dashboard' } });
if (r.getResponseCode() === 200) {
var names = JSON.parse(r.getContentText()).map(function (f) { return f.name; })
.filter(function (n) { return /^官網訂單匯出_\d{8}-\d{8}\.csv$/.test(n); })
.sort(function (a, b) { return a.slice(-12) < b.slice(-12) ? 1 : -1; });
if (names.length) return names[0];
}
} catch (e) { console.warn('找訂單匯出檔：' + e.message); }
return ORDER_DEFAULT;
}

/**
 * 寫「優惠規劃（參考）」分頁：規劃表欄位照 coupon_gen.py 產出；
 * 訂單使用次數＝官網訂單匯出裡用了該碼的訂單數（含取消、退貨，主管月初問的「用了幾次」，逐字稿 5:29），統計期間取訂單檔名。
 */
function syncPlanFromGithub_(force) {
var cache = CacheService.getDocumentCache();
if (!force && cache.get('lumi_plan_sync')) return;
var ss = SpreadsheetApp.getActive();
var res = UrlFetchApp.fetch(GH_RAW + encodeURIComponent(PLAN_FILE), { muteHttpExceptions: true });
if (res.getResponseCode() !== 200) throw new Error('GitHub 找不到 ' + PLAN_FILE + '（' + res.getResponseCode() + '），沿用分頁現有資料');
var book = readXlsx_(res.getBlob());
var t = (book[Object.keys(book)[0]] || []).filter(function (r) { return r.join('') !== ''; });
var head = (t[0] || []).map(function (h) { return String(h).trim(); });
var need = ['編號', '優惠名稱', '優惠類型', '開始日', '結束日', '需優惠碼', '代碼／前綴', '每碼可用次數', '每會員限用次數', '可否與自動折扣併用', '審核狀態'];
var miss = need.filter(function (n) { return head.indexOf(n) < 0; });
if (miss.length) throw new Error(PLAN_FILE + ' 缺少欄位：' + miss.join('、') + '，沿用分頁現有資料');
var of = latestOrderFile_();
var or = UrlFetchApp.fetch(GH_DATA_RAW + encodeURIComponent(of), { muteHttpExceptions: true });
if (or.getResponseCode() !== 200) throw new Error('GitHub 找不到 data/' + of + '（' + or.getResponseCode() + '），沿用分頁現有資料');
var csv = Utilities.parseCsv(or.getContentText('UTF-8').replace(/^\uFEFF/, ''));
var oc = csv[0].map(function (h) { return String(h).trim(); }).indexOf('優惠代碼');
if (oc < 0) throw new Error(of + ' 找不到「優惠代碼」欄');
var used = {};
csv.slice(1).forEach(function (r) { var c = String(r[oc] || '').trim(); if (c) used[c] = (used[c] || 0) + 1; });
var pm = of.match(/(\d{4})(\d{2})(\d{2})-(\d{4})(\d{2})(\d{2})/);
var period = pm ? Number(pm[2]) + '/' + Number(pm[3]) + '–' + Number(pm[5]) + '/' + Number(pm[6]) : '';
var day = function (v) { return typeof v === 'number' ? fmtDate_(new Date((v - 25569) * 86400000)) : String(v || ''); };
var extra = ['對象', '優惠內容']; // 選填欄位：給網頁「優惠查詢」顯示，規劃檔沒有這欄就留空
var out = [need.concat(['訂單使用次數', '統計期間'], extra)];
t.slice(1).forEach(function (r) {
var o = {};
head.forEach(function (h, j) { o[h] = r[j]; });
if (!String(o['編號'] || '').trim()) return;
var row = need.map(function (n) { return /^(開始日|結束日)$/.test(n) ? day(o[n]) : (o[n] === undefined ? '' : o[n]); });
var code = String(o['代碼／前綴'] || '').trim(), isCode = o['需優惠碼'] === '是' && code;
row.push(isCode ? (used[code] || 0) : '');
row.push(isCode ? period : '');
extra.forEach(function (n) { row.push(o[n] === undefined || o[n] === null ? '' : o[n]); });
out.push(row);
});
var p = ss.getSheetByName(PLAN) || ss.insertSheet(PLAN);
p.clear();
p.getRange(1, 1, out.length, out[0].length).setValues(out);
p.getRange(1, 1, 1, out[0].length).setFontWeight('bold').setBackground('#e8eaed');
p.setFrozenRows(1);
if (out.length > 1) p.getRange(2, 4, out.length - 1, 2).setNumberFormat('yyyy-mm-dd');
p.getRange('A1').setNote('資料來源：GitHub outputs/' + PLAN_FILE + '（coupon_gen.py）；訂單使用次數＝data/' + of + ' 中用了該碼的訂單數（含取消、退貨）。' + Utilities.formatDate(new Date(), 'Asia/Taipei', 'yyyy-MM-dd HH:mm') + ' 讀入（B-9）');
cache.put('lumi_plan_sync', '1', WEEK_SYNC_SEC);
}

/** 主管摘要裡「■ 新增素材建議」底下的每一條（・開頭） */
/** 加碼追蹤（逐字稿 8:45）：讀 GitHub 上 Python scale_monitor.py 產出的 加碼追蹤_<今天>.xlsx，寫進「加碼追蹤」分頁 */
function syncScaleFromGithub_(force) {
  var cache = CacheService.getDocumentCache();
  if (!force && cache.get('lumi_scale_sync')) return;
  var ss = SpreadsheetApp.getActive();
  var name = '加碼追蹤_' + fmtDate_(readSettings_(ss).today) + '.xlsx';
  var res = UrlFetchApp.fetch(GH_RAW + encodeURIComponent(name), { muteHttpExceptions: true });
  if (res.getResponseCode() !== 200) throw new Error('GitHub 找不到 ' + name + '（' + res.getResponseCode() + '），沿用分頁現有資料');
  var book = readXlsx_(res.getBlob());
  var rows = book[Object.keys(book)[0]] || [];
  rows = rows.filter(function (r) { return r.join('') !== ''; });
  if (rows.length < 1 || rows[0].indexOf('狀態') < 0) throw new Error(name + ' 格式不符（找不到「狀態」欄）');
  var width = Math.max.apply(null, rows.map(function (r) { return r.length; }));
  var grid = rows.map(function (r) { var x = r.slice(); while (x.length < width) x.push(''); return x; });
  var sh = ss.getSheetByName('加碼追蹤') || ss.insertSheet('加碼追蹤');
  sh.clear();
  sh.getRange(1, 1, grid.length, width).setValues(grid);
  sh.getRange(1, 1, 1, width).setFontWeight('bold').setBackground('#e8eaed');
  sh.setFrozenRows(1);
  cache.put('lumi_scale_sync', '1', WEEK_SYNC_SEC);
}

function suggestLines_(rows) {
  var out = [], on = false;
  rows.forEach(function (r) {
    var s = String((r || []).filter(function (x) { return x !== ''; })[0] || '').trim();
    if (!s) return;
    if (/^■/.test(s)) { on = s.indexOf('新增素材建議') >= 0; return; }
    if (on && /^・/.test(s)) out.push(s.replace(/^・\s*/, ''));
  });
  return out;
}

/** 讀 xlsx：回傳 { 工作表名稱: 二維陣列 }（數字欄轉成數字） */
function readXlsx_(blob) {
  var files = {};
  Utilities.unzip(blob.setContentType('application/zip')).forEach(function (p) { files[p.getName()] = p; });
  var ns = XmlService.getNamespace('http://schemas.openxmlformats.org/spreadsheetml/2006/main');
  var rns = XmlService.getNamespace('r', 'http://schemas.openxmlformats.org/officeDocument/2006/relationships');
  var xml = function (n) { return XmlService.parse(files[n].getDataAsString('UTF-8')).getRootElement(); };
  var txt = function (el) { var s = ''; el.getDescendants().forEach(function (d) { if (d.getType() === XmlService.ContentTypes.TEXT) s += d.asText().getText(); }); return s; };
  var shared = [];
  if (files['xl/sharedStrings.xml']) xml('xl/sharedStrings.xml').getChildren('si', ns).forEach(function (si) { shared.push(txt(si)); });
  var rels = {};
  xml('xl/_rels/workbook.xml.rels').getChildren().forEach(function (r) { rels[r.getAttribute('Id').getValue()] = r.getAttribute('Target').getValue(); });
  var out = {};
  xml('xl/workbook.xml').getChild('sheets', ns).getChildren('sheet', ns).forEach(function (s) {
    var path = 'xl/' + rels[s.getAttribute('id', rns).getValue()].replace(/^\/?xl\//, '');
    if (!files[path]) return;
    var rows = [];
    XmlService.parse(files[path].getDataAsString('UTF-8')).getRootElement().getChild('sheetData', ns).getChildren('row', ns).forEach(function (row) {
      var cellsOut = [];
      row.getChildren('c', ns).forEach(function (c) {
        var ref = c.getAttribute('r').getValue().replace(/\d+/g, ''), idx = 0;
        for (var k = 0; k < ref.length; k++) idx = idx * 26 + (ref.charCodeAt(k) - 64);
        var t = c.getAttribute('t') ? c.getAttribute('t').getValue() : '', v = '';
        if (t === 'inlineStr') v = txt(c);
        else {
          var ve = c.getChild('v', ns); v = ve ? ve.getText() : '';
          if (t === 's') v = shared[Number(v)] || '';
          else if (t !== 'str' && t !== 'b' && v !== '' && !isNaN(Number(v))) v = Number(v);
        }
        cellsOut[idx - 1] = v;
      });
      for (var j = 0; j < cellsOut.length; j++) if (cellsOut[j] === undefined) cellsOut[j] = '';
      rows[Number(row.getAttribute('r').getValue()) - 1] = cellsOut;
    });
    for (var i = 0; i < rows.length; i++) if (!rows[i]) rows[i] = [];
    out[s.getAttribute('name').getValue()] = rows;
  });
  return out;
}

/* ---------------- 版面輸出 ---------------- */
function Dash_() { this.rows = []; this.styles = []; this.fmts = []; this.merges = []; }
Dash_.prototype.push_ = function (vals, style, fmt, opt) {
  var x = vals.slice(0, W); while (x.length < W) x.push('');
  this.rows.push(x); this.styles.push(style); this.fmts.push(fmt || null); this.merges.push(opt || null);
};
Dash_.prototype.title = function (t, sub) { this.push_([t], 'title'); this.push_([sub], 'subtitle'); this.push_(['🔄 立即更新 →', false, '勾一下就會重新計算（打開檔案時也會自動更新）'], 'refresh'); };
Dash_.prototype.section = function (t, rules) { this.push_([], 'gap'); this.push_([t, '', '', '', '', '', rules, '', '', ''], 'section', null, { mergeFrom: 0, mergeTo: 5, merge2From: 6, merge2To: W - 1 }); };
Dash_.prototype.row = function (vals, style, fmt, opt) { this.push_(vals, style || 'plain', fmt, opt); };
Dash_.prototype.note = function (t) { this.push_([t], 'note', null, { mergeFrom: 0, mergeTo: W - 1 }); };
Dash_.prototype.flush = function (ss) {
  var sh = ss.getSheetByName(DASH) || ss.insertSheet(DASH, 0);
  sh.getRange(1, 1, sh.getMaxRows(), sh.getMaxColumns()).breakApart();
  sh.clear(); sh.clearConditionalFormatRules();
  if (sh.getMaxColumns() < W) sh.insertColumnsAfter(sh.getMaxColumns(), W - sh.getMaxColumns());
  var n = this.rows.length;
  if (sh.getMaxRows() < n + 5) sh.insertRowsAfter(sh.getMaxRows(), n + 5 - sh.getMaxRows());
  sh.getRange(1, 1, n, W).setValues(this.rows).setFontFamily('Noto Sans TC').setFontSize(10).setVerticalAlignment('middle').setWrap(true);
  var bg = { title: '#ffffff', section: '#1a73e8', label: '#e8eaed', kpi: '#f1f8ff', sub: '#f8f9fa' };
  for (var i = 0; i < n; i++) {
    var r = sh.getRange(i + 1, 1, 1, W), s = this.styles[i];
    if (s === 'title') sh.getRange(i + 1, 1).setFontSize(18).setFontWeight('bold');
    else if (s === 'subtitle' || s === 'note') r.setFontColor('#5f6368').setFontSize(9);
    else if (s === 'section') { r.setBackground(bg.section).setFontColor('#ffffff').setFontWeight('bold'); sh.getRange(i + 1, 1).setFontSize(12).setWrap(false); sh.getRange(i + 1, 7).setHorizontalAlignment('right').setFontSize(9); }
    else if (s === 'label') r.setBackground(bg.label).setFontWeight('bold');
    else if (s === 'kpi') r.setBackground(bg.kpi).setFontSize(16).setFontWeight('bold').setHorizontalAlignment('center');
    else if (s === 'sub') r.setBackground(bg.sub).setFontWeight('bold');
    if (s === 'title' || s === 'subtitle') sh.getRange(i + 1, 1, 1, W).merge();
    var f = this.fmts[i];
    if (f) Object.keys(f).forEach(function (k) { sh.getRange(i + 1, Number(k) + 1).setNumberFormat(f[k]); });
    var m = this.merges[i];
    if (m) sh.getRange(i + 1, m.mergeFrom + 1, 1, m.mergeTo - m.mergeFrom + 1).merge();
    if (m && m.merge2From != null) sh.getRange(i + 1, m.merge2From + 1, 1, m.merge2To - m.merge2From + 1).merge();
  }
  // 狀態顏色
  var all = sh.getRange(1, 1, n, W), rules = [];
  var addRule = function (txt, color) { rules.push(SpreadsheetApp.newConditionalFormatRule().whenTextStartsWith(txt).setBackground(color).setRanges([all]).build()); };
  addRule('✔', '#e6f4ea'); addRule('▶', '#d2e3fc'); addRule('✖', '#fce8e6'); addRule('⏳', '#fef7e0'); addRule('🔒', '#eeeeee');
  addRule('🔴', '#fce8e6'); addRule('🟡', '#fef7e0'); addRule('🟢', '#e6f4ea'); addRule('⬆', '#e6f4ea'); addRule('⏸', '#fce8e6'); addRule('👀', '#fef7e0');
  sh.setConditionalFormatRules(rules);
  [180, 170, 110, 120, 110, 140, 120, 150, 110, 120].forEach(function (wd, j) { sh.setColumnWidth(j + 1, wd); });
  sh.getRange('B3').insertCheckboxes().setValue(false);
  sh.getRange('A3').setFontWeight('bold').setFontColor('#1a73e8');
  sh.getRange('C3').setFontColor('#5f6368').setFontSize(9).setWrap(false);
  sh.setFrozenRows(3);
  sh.setHiddenGridlines(true);
  sh.getProtections(SpreadsheetApp.ProtectionType.SHEET).forEach(function (p) { p.remove(); });
  var prot = sh.protect().setDescription('儀表板由程式產生');
  prot.setWarningOnly(true);
  prot.setUnprotectedRanges([sh.getRange('B3')]);
};

/* ---------------- 小工具 ---------------- */
function colLetter_(n) { var s = ''; while (n > 0) { var m = (n - 1) % 26; s = String.fromCharCode(65 + m) + s; n = Math.floor((n - 1) / 26); } return s; }
function toDate_(v) {
  if (v instanceof Date) return new Date(v.getFullYear(), v.getMonth(), v.getDate());
  if (!v) return null;
  var m = String(v).match(/(\d{4})[-\/](\d{1,2})[-\/](\d{1,2})/);
  return m ? new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])) : null;
}
function overlap_(a1, a2, b1, b2) { return a1 && a2 && b1 && b2 && a1 <= b2 && b1 <= a2; }
function daysBetween_(a, b) { return Math.round((b - a) / 86400000); }
function fmtDate_(d) { return d ? Utilities.formatDate(d, 'Asia/Taipei', 'yyyy-MM-dd') : ''; }
function fmtMD_(d) { return d ? (d.getMonth() + 1) + '/' + d.getDate() : '?'; }
function fmtNum_(n) { return Number(n || 0).toLocaleString('en-US'); }
function num_(v) { if (v === '' || v == null) return ''; var s = String(v); return /%$/.test(s) ? s : (isNaN(Number(v)) ? v : Number(v)); }
function pct_(v) {
  if (v === '' || v == null) return null;
  if (typeof v === 'number') return v > 1 ? v / 100 : v;
  var m = String(v).match(/-?[\d.]+/); if (!m) return null;
  var x = Number(m[0]); return String(v).indexOf('%') >= 0 || x > 1 ? x / 100 : x;
}
