/**
 * lumi 活動系統（Apps Script 網頁應用程式）
 * 逐字稿 11:14：「一個地方，打開就看到每一檔活動現在走到哪：
 *   提案、主管審核、優惠碼、素材、上線後的成效都串在一起，不用我到處問、到處貼。」
 *
 * 第一步：把「儀表板」分頁（由「程式碼.gs」產生）原樣搬到網頁，
 *   組員改儀表板的計算或欄位，網頁自動跟著變，不重算、不改「程式碼.gs」。
 * 加上：點「② 每檔活動走到哪」的活動，展開提案明細、審核、優惠碼、文案、腳本、方圖／直圖、短影音。
 *   細節資料讀活動主檔與 GitHub 系統產出（data/提案_<月>_AI草稿.csv、outputs/素材_<月>/）。
 * 本檔函式一律以 web 開頭，不與「程式碼.gs」的函式撞名。
 */
var WEB_REPO = 'Linnnj1207/ecommerce-campaign-automation';
var WEB_BRANCH = 'main';
var WEB_CACHE_SEC = 300; // GitHub 資料快取 5 分鐘；網頁上按「立即更新」會略過快取
var WEB_DASH = '儀表板';

/**
 * 開發預覽模式：網頁還在製作中，讓組員不用登記帳號也能看到完整頁面。
 * 開啟：Apps Script「專案設定 → 指令碼屬性」新增 LUMI_PREVIEW_MODE = on
 *   可選 LUMI_PREVIEW_ROLE = 主管／行銷／設計（預設 主管，看到最完整的畫面）
 * 關閉：刪掉 LUMI_PREVIEW_MODE 或改成 off，就回到依帳號登入的權限控管。
 * 預覽模式下不檢查角色，任何拿到網址的人都能操作，正式上線前務必關閉。
 */
function webPreview_() {
  var props = PropertiesService.getScriptProperties();
  if (String(props.getProperty('LUMI_PREVIEW_MODE') || '').trim().toLowerCase() !== 'on') return '';
  var role = String(props.getProperty('LUMI_PREVIEW_ROLE') || '').trim();
  return ['主管', '行銷', '設計'].indexOf(role) >= 0 ? role : '主管';
}

function webRole_(ignorePreview) {
  var preview = webPreview_();
  if (preview && !ignorePreview) return preview;
  var email = String(Session.getActiveUser().getEmail() || '').trim().toLowerCase();
  switch (email) {
    case 'linnnj.pan@gmail.com': return '主管';
    case 'billychan2646@gmail.com': return '行銷';
    case 'smile90621@gmail.com': return '設計';
    default: return '';
  }
}

function requireWebRole_(allowed) {
  var role = webRole_();
  if (!role) throw new Error('目前的 Google 帳號沒有使用此系統的權限。');
  if (webPreview_()) return role; // 預覽模式：所有操作都開放
  if (allowed && allowed.indexOf(role) === -1) throw new Error('此角色無法執行這項操作。');
  return role;
}

function doGet() {
  if (!webRole_()) {
    return HtmlService.createHtmlOutput('<main lang="zh-Hant"><h1>此帳號沒有存取權限</h1><p>請使用已登記的 Google 帳號開啟系統。</p></main>').setTitle('lumi 活動系統');
  }
  return HtmlService.createTemplateFromFile('Index').evaluate()
    .setTitle('電商活動提案與投放自動化｜lumi')
    .addMetaTag('viewport', 'width=device-width, initial-scale=1')
    .setXFrameOptionsMode(HtmlService.XFrameOptionsMode.ALLOWALL);
}

/**
 * 讀組員的「儀表板」分頁，依 ①②③… 切成段落（標題、說明、表格列），給網頁用第一版的樣式顯示。
 * 組員改儀表板內容或新增段落，網頁自動跟著變，不重算、不改「程式碼.gs」。
 */
function webDashSections_(ss) {
  var sh = ss.getSheetByName(WEB_DASH);
  var res = { updated: '', sections: [] };
  if (!sh) return res;
  var v = sh.getDataRange().getDisplayValues();
  var cur = null;
  for (var r = 0; r < v.length; r++) {
    var row = v[r].map(function (x) { return String(x).trim(); });
    var first = row[0];
    if (/^更新時間/.test(first)) { res.updated = first; continue; }
    if (/^[\u2460-\u2473]/.test(first)) {
      cur = { title: first, note: row.slice(1).filter(String).join('｜'), rows: [], charts: [], row: r + 1 };
      res.sections.push(cur);
      continue;
    }
    if (!cur) continue;
    var last = -1;
    for (var c = row.length - 1; c >= 0; c--) if (row[c] !== '') { last = c; break; }
    if (last < 0) continue;
    cur.rows.push(row.slice(0, last + 1));
  }
  // 圖表：依錨點列放進對應段落
  try {
    sh.getCharts().forEach(function (ch) {
      try {
        // 「素材估算淨貢獻」那張只用一週且含需觀察素材（逐字稿 8:27），網頁改在月底回饋用近一個月資料自己畫，不送這張
        var title = ''; try { title = String(ch.getOptions().get('title') || ''); } catch (e2) { /* 讀不到標題就照送 */ }
        if (/素材估算淨貢獻/.test(title)) return;
        var at = ch.getContainerInfo().getAnchorRow(), sec = null;
        res.sections.forEach(function (x) { if (x.row <= at) sec = x; });
        if (sec) sec.charts.push('data:image/png;base64,' + Utilities.base64Encode(ch.getAs('image/png').getBytes()));
      } catch (e) { console.warn('圖表：' + e.message); }
    });
  } catch (e) { console.warn('圖表：' + e.message); }
  return res;
}

/** 網頁呼叫：每檔活動的細節（點開活動時用） */
function lumiReplayRevision_(ss) {
  var sheet = ss.getSheetByName(WEEK);
  if (!sheet) return '';
  var row = sheet.getRange('A2:B2').getDisplayValues()[0];
  return row[0] === '資料來源：n8n 現場重跑驗收' ? row[1] : '';
}

function webGetData(noCache, refresh) {
  var role = requireWebRole_();
  if (role === '設計') refresh = false;
  var ss = SpreadsheetApp.getActive();
  var revision = lumiReplayRevision_(ss);
  if (revision && role !== '設計') {
    var lock = LockService.getScriptLock();
    lock.waitLock(15000);
    try {
      var props = PropertiesService.getScriptProperties();
      if (props.getProperty('lumi_replay_revision') !== revision) {
        refreshLocked_(ss, true);
        SpreadsheetApp.flush();
        props.setProperty('lumi_replay_revision', revision);
      }
    } finally {
      lock.releaseLock();
    }
  }
  // refresh＝true：先執行「程式碼.gs」的 refresh_()，等同在試算表勾「🔄 立即更新」
  if (refresh) {
    // 有 n8n 回寫週報時，沿用該週報並繼續更新儀表板。
    if (!revision && typeof syncWeekFromGithub_ === 'function') {
      try { syncWeekFromGithub_(true); } catch (e) { console.warn('週報同步：' + e.message); }
    }
    if (typeof syncScaleFromGithub_ === 'function') { try { syncScaleFromGithub_(true); } catch (e) { console.warn('加碼追蹤同步：' + e.message); } }
if (typeof syncPlanFromGithub_ === 'function') { try { syncPlanFromGithub_(true); } catch (e) { console.warn('優惠規劃同步：' + e.message); } }
  }
  if (refresh && typeof refresh_ === 'function') refresh_();
  var today = webToday_(ss);
  var master = webReadMaster_(ss);
  var month = webMonth_(master);
  var couponMonth = webCouponMonth_(new Date(), PropertiesService.getScriptProperties().getProperty('LUMI_COUPON_MONTH'));
  // R05：素材綁定活動主檔的核准版本
var verMap = {};
master.forEach(function (r) { var v = String(r['核准版本'] || '').trim().toLowerCase(); if (v) verMap[String(r['活動編號'])] = v; });
var gh = webGithub_(month, noCache, verMap);
  var week = webReadWeek_(ss);
  var edits = webReadEdits_(ss);

  var campaigns = master.map(function (r) {
    var id = String(r['活動編號']);
    var p = gh.proposals[id] || {};
    var approved = r['審核狀態'] === '審核通過';
    var platforms = String(r['投放平台'] || '');
    var needVideo = platforms.indexOf('短影音') >= 0;
    var start = webDate_(r['開始日']), end = webDate_(r['結束日']);
    var code = String(r['優惠碼'] || '').trim();
    var needCode = /結帳輸入|代碼/.test(String(r['優惠內容'] || '')) || p['優惠類型'] === '活動碼';
    var files = gh.files[id] || {};
    var script = gh.scripts[id] || null;

    // 上線狀態
    var live = 'wait', liveText = '';
    if (start) {
      if (today < start) { live = 'wait'; liveText = webDays_(today, start) + ' 天後開始'; }
      else if (end && today > end) { live = 'done'; liveText = '已結束'; }
      else { live = 'run'; liveText = '進行中'; }
    }
    var hasPerf = r['廣告花費（NT$）'] !== '' && r['廣告花費（NT$）'] !== null && r['廣告花費（NT$）'] !== undefined;

    return {
      id: id,
      name: r['活動名稱'] || '',
      period: webMD_(start) + '–' + webMD_(end),
      startMonth: start ? Utilities.formatDate(start, 'Asia/Taipei', 'yyyy-MM') : '',
      endDate: end ? Utilities.formatDate(end, Session.getScriptTimeZone(), 'yyyy-MM-dd') : '',
      audience: r['對象'] || '',
      offer: r['優惠內容'] || '',
      platforms: platforms,
      // ① 提案（R03、R04、R06）
      proposal: {
        type: p['優惠類型'] || '',
        title: p['主標'] || '', subtitle: p['副標'] || '',
        color: p['排版色系參考'] || '', model: p['模特參考'] || '', basis: p['發想依據'] || '',
        combos: [1, 2, 3].map(function (n) {
          return { name: p['組合' + n] || '', pay: p['組合' + n + '_實付'] || '', margin: p['組合' + n + '_毛利率'] || '',
                   worst: p['組合' + n + '_最慘疊加毛利率'] || '', orig: p['組合' + n + '_原價'] || '' };
        }).filter(function (c) { return c.name; }),
        worstMargin: r['試算最低毛利'] || p['最慘毛利率'] || '',
        light: p['毛利燈號'] || '', check: p['系統檢核'] || '',
        worstCase: p['最慘情境'] || '', threshold: p['門檻'] || ''
      },
      // ② 主管審核（R05）
      review: {
        status: r['審核狀態'] || '草稿', version: r['送審版本'] || '', approvedVersion: r['核准版本'] || '',
        reviewer: r['LINE 審核人'] || '', comment: r['審核意見'] || '', link: r['核准稿連結'] || ''
      },
      approved: approved, // R08：未核准，後面全部鎖住
      // ③ 優惠碼（R10–R16）
      coupon: {
        need: needCode, code: code,
        expire: r.__d['到期時間'] || r.__d['到期日'] || '', perCode: r.__d['每碼限用'] || '',
        perMember: r.__d['每會員限用'] || '', stack: r.__d['可否併用'] || ''
      },
      // ④ 素材（R20–R25）
      creative: {
        status: r['素材狀態'] || '', release: r['製作放行'] || '',
        ver: (gh.vers || {})[id] || null,
square: files['方圖'] || '', story: files['直圖'] || '',
        needVideo: needVideo, video: files['短影音_有聲'] || files['短影音'] || '',
        script: webMergeScript_(script, edits.scripts[id], r), copy: webMergeCopy_(id, gh.copy[id] || [], edits.copy, r)
      },
      // ⑤ 上線與成效（R27–R29）
      live: live, liveText: liveText,
      perf: hasPerf ? {
        range: r.__d['成效區間'] || '', spend: r['廣告花費（NT$）'], purchases: r['購買數'],
        revenue: r['購買金額（NT$）'], cpa: r['CPA（NT$）'], roas: r['ROAS']
      } : null
    };
  });
  // 素材往返審核：每檔每種素材還沒確認的意見數（活動卡顯示「💬 n 則待處理」）
  var reviewOpen = webReviewOpenCounts_();
  campaigns.forEach(function (c) {
    var r = reviewOpen[c.id];
    c.creative.reviewOpen = r && r.ver === c.review.approvedVersion ? r : {};
  });

  if (role === '設計') {
    return {
      role: role, preview: !!webPreview_(), month: month, ghError: gh.error || '',
      campaigns: campaigns.filter(function (c) { return c.approved; }).map(function (c) {
        return {
          id: c.id, name: c.name, period: c.period, platforms: c.platforms,
          approved: true, creative: c.creative, coupon: { code: c.coupon.code },
          proposal: { title: c.proposal.title, subtitle: c.proposal.subtitle,
            color: c.proposal.color, model: c.proposal.model },
          review: { approvedVersion: c.review.approvedVersion }
        };
      })
    };
  }

  return {
    role: role, preview: !!webPreview_(),
    updated: Utilities.formatDate(new Date(), 'Asia/Taipei', 'yyyy-MM-dd HH:mm'),
    today: Utilities.formatDate(today, 'Asia/Taipei', 'yyyy-MM-dd'),
    month: month, repo: 'https://github.com/' + WEB_REPO,
    ghError: gh.error || '',
    campaigns: campaigns,
    week: week,
    dash: webDashSections_(ss),
    decisions: webReadDecisions_(ss),
weekSend: webReadWeekSend_(ss),
    greenMargin: webGreenMargin_(ss),
    coupons: webCoupons_(ss, campaigns.filter(function (c) { return c.startMonth === couponMonth; }), couponMonth, noCache),
    couponPlan: (webPreview_() || webRole_(true) === '行銷') ? (webReadTable_(ss, '優惠規劃（參考）') || { head: [], rows: [] }) : null,
    scale: webReadScale_(ss),
    rankType: webReadTable_(ss, '活動類型排行'),
    rankAct: webReadTable_(ss, '活動排行'),
    bonus: webBonus_(today, noCache)
  };
}

/* ---------------- 加分項：活動毛利檢討、素材 A/B 比較（Python 產出，GitHub 只讀） ---------------- */

/**
 * 讀 GitHub outputs/ 的兩份 Python 報表（檔名帶「今天」日期）：
 *   活動毛利檢討_<今天>.xlsx（margin_review.py）→ 工作表「檢討總表」
 *   素材AB比較_<今天>.xlsx（ab_test.py）→ 工作表「比較結果」「素材明細」
 *   素材淨貢獻_<今天>.xlsx（creative_profit.py）→ 工作表「素材排行」（月底回饋，逐字稿 10:34、11:14）
 * 回傳 { review, ab, abDetail, profit: {head, rows}|null, date }
 */
function webBonus_(today, noCache) {
  var date = Utilities.formatDate(today, 'Asia/Taipei', 'yyyy-MM-dd');
  var cache = CacheService.getScriptCache(), key = 'web_bonus_' + date;
  if (!noCache) { var hit = cache.get(key); if (hit) return JSON.parse(hit); }
  var read = function (name) {
    try {
      var url = 'https://raw.githubusercontent.com/' + WEB_REPO + '/' + WEB_BRANCH + '/outputs/' + encodeURIComponent(name + '_' + date + '.xlsx');
      var r = UrlFetchApp.fetch(url, { muteHttpExceptions: true });
      return r.getResponseCode() === 200 && typeof readXlsx_ === 'function' ? readXlsx_(r.getBlob()) : null;
    } catch (e) { console.warn(name + '：' + e.message); return null; }
  };
  var table = function (book, sheet) {
    var t = book && book[sheet];
    if (!t || !t.length) return null;
    var head = (t[0] || []).map(function (h) { return String(h).trim(); });
    var rows = t.slice(1).filter(function (r) { return r.join('') !== ''; })
      .map(function (r) { return head.map(function (_, j) { return r[j] === undefined || r[j] === null ? '' : String(r[j]); }); });
    return { head: head, rows: rows };
  };
  var review = read('活動毛利檢討'), ab = read('素材AB比較'), profit = read('素材淨貢獻');
  var out = { date: date, review: table(review, '檢討總表'), ab: table(ab, '比較結果'), abDetail: table(ab, '素材明細'), profit: table(profit, '素材排行') };
  try { cache.put(key, JSON.stringify(out), WEB_CACHE_SEC); } catch (e) { /* 超過快取大小就不快取 */ }
  return out;
}

/* ---------------- 人做決定：送審／重新送審（R05） ---------------- */

/**
 * 網頁按「送審」或「重新送審」。
 *   草稿 → 待審（版本不變；空白則 v1）
 *   退回 → 待審（版本 +1，例：v1 → v2），清空核准版本與審核人，舊版素材不可再用
 *   待審、審核通過 → 不可送
 * 只寫活動主檔的「審核狀態、送審版本、核准版本、LINE 審核人、審核意見」，
 * n8n「lumi 06 LINE 主管審核」會讀「待審」與送審版本推卡片給主管。每次動作記在「送審紀錄」分頁。
 */
function webSubmit(id, note) {
  requireWebRole_(['主管', '行銷']);
  var lock = LockService.getDocumentLock();
  if (!lock.tryLock(10000)) throw new Error('有人正在更新活動主檔，請稍後再試');
  try {
    var ss = SpreadsheetApp.getActive();
    var sh = ss.getSheetByName('活動主檔');
    var v = sh.getDataRange().getDisplayValues();
    var h = -1;
    for (var i = 0; i < Math.min(v.length, 20); i++) {
      if (v[i].some(function (c) { return String(c).trim() === '活動編號'; })) { h = i; break; }
    }
    if (h < 0) throw new Error('活動主檔找不到「活動編號」標題列');
    var head = v[h].map(function (c) { return String(c).trim(); });
    var col = function (n) {
      var j = head.indexOf(n);
      if (j < 0) throw new Error('活動主檔缺少欄位：' + n);
      return j + 1;
    };
    var r = -1;
    for (var k = h + 1; k < v.length; k++) if (String(v[k][col('活動編號') - 1]).trim() === id) { r = k; break; }
    if (r < 0) throw new Error('活動主檔找不到 ' + id);
    var row = r + 1;
    var status = String(v[r][col('審核狀態') - 1]).trim() || '草稿';
    // R06（逐字稿 2:45「不要做到賠錢」）：最慘疊加毛利 < 0 不能送審
    var mIdx = -1;
    head.forEach(function (h0, j) { if (mIdx < 0 && /最低毛利|最慘毛利/.test(h0)) mIdx = j; });
    if (mIdx >= 0) {
      var mt = String(v[r][mIdx]).trim(), mm = mt.match(/-?[\d.]+/);
      if (mm) {
        var mv = Number(mm[0]);
        if (mt.indexOf('%') < 0 && Math.abs(mv) <= 1) mv = mv * 100;
        if (mv < 0) throw new Error(id + ' 最慘疊加毛利率 ' + mv.toFixed(1) + '%，會賠錢，不能送審。請先調整優惠內容並重算毛利（R06）');
      }
    }
    var ver = String(v[r][col('送審版本') - 1]).trim();
    var n = Number((ver.match(/\d+/) || [0])[0]);
    var now = Utilities.formatDate(new Date(), 'Asia/Taipei', 'yyyy-MM-dd HH:mm');
    note = String(note || '').trim();
    var action, newVer;
    if (status === '草稿') {
      action = '送審'; newVer = 'v' + Math.max(n, 1);
    } else if (status === '退回') {
      if (!note) throw new Error('重新送審請先寫「這版改了什麼」');
      action = '重新送審'; newVer = 'v' + (n + 1);
    } else {
      throw new Error(id + ' 目前是「' + status + '」，不能送審');
    }
    sh.getRange(row, col('審核狀態')).setValue('待審');
    sh.getRange(row, col('送審版本')).setValue(newVer);
    if (action === '重新送審') {
      sh.getRange(row, col('核准版本')).setValue('');
      sh.getRange(row, col('LINE 審核人')).setValue('');
    }
    sh.getRange(row, col('審核意見')).setValue(newVer + ' ' + action + '（網頁 ' + now + '）' + (note ? '：' + note : ''));
    webLog_(ss, [now, id, String(v[r][col('活動名稱') - 1]), action, ver || '—', newVer, status,
                 String(v[r][col('審核意見') - 1]), note, Session.getActiveUser().getEmail() || '']);
    SpreadsheetApp.flush();
  } finally {
    lock.releaseLock();
  }
  // 送審後自動推 LINE 審核卡片給主管（n8n lumi 06「遠端送審」入口，只推這一檔；R05）
  // 企業回饋：主管審案習慣看簡報 → 送審時自動做一份直式提案簡報，只分享給主管；失敗不擋送審
  var deck = '';
  try { deck = webMakeDeck_(id); } catch (e) { console.warn('提案簡報產生失敗：' + e); }
  var line = webCallN8n_('lumi-06', { source: 'apps-script', proposal: id, deck: deck });
  if (typeof refresh_ === 'function') { try { refresh_(); } catch (e) { console.warn(e); } }
  var out = webGetData(false, false);
  out.lineNotice = { ok: line.ok, message: line.ok ? '已用 LINE 推給主管審核' : line.message };
  return out;
}

function webLog_(ss, row) {
  var sh = ss.getSheetByName('送審紀錄');
  if (!sh) {
    sh = ss.insertSheet('送審紀錄');
    sh.appendRow(['時間', '活動編號', '活動名稱', '動作', '原版本', '新版本', '原狀態', '原審核意見（主管）', '說明（這版改了什麼）', '操作者']);
    sh.setFrozenRows(1);
    sh.getRange(1, 1, 1, 10).setFontWeight('bold').setBackground('#f3ece8');
  }
  sh.appendRow(row);
}

/* ---------------- 人做決定：採納／不採納投放調整建議（R28、R34） ---------------- */

var WEB_DECIDE_TAB = '投放決策紀錄';
var WEB_DECIDE_MAX = 3; // R34：一次不要同時調太多支（加碼＋暫停合計）

/** 讀「投放決策紀錄」：同一週、同平台、同素材以最後一筆為準 */
function webReadDecisions_(ss) {
  var sh = ss.getSheetByName(WEB_DECIDE_TAB), out = {};
  if (!sh || sh.getLastRow() < 2) return out;
  sh.getRange(2, 1, sh.getLastRow() - 1, Math.max(8, Math.min(11, sh.getLastColumn()))).getDisplayValues().forEach(function (r) {
    out[r[1] + '|' + r[2] + '|' + r[3]] = { time: r[0], week: r[1], platform: r[2], ad: r[3], suggestion: r[4], decision: r[5], note: r[6], by: r[7],
                                         budgetFrom: r[8] || '', budgetTo: r[9] || '', text: r[10] || '' };
  });
  return out;
}

/**
 * 網頁按「採納」或「不採納」。決定記在「投放決策紀錄」分頁（只新增列，不改其他分頁）。
 * 採納加碼或暫停時檢查 R34：同一週已採納的加碼＋暫停不可超過 3 支。
 */
/** 讀一個「標題列＋資料列」的分頁（n8n 把 Python 產出的 CSV 寫進來）；沒有分頁時回傳 null */
function webReadTable_(ss, name) {
  var sh = ss.getSheetByName(name);
  if (!sh || sh.getLastRow() < 2) return null;
  var v = sh.getDataRange().getDisplayValues();
  return { head: v[0], rows: v.slice(1).filter(function (r) { return r.join('') !== ''; }) };
}

/** 「加碼追蹤」分頁（n8n 每天跑 scale_monitor.py 後寫入）：沒有分頁時回傳 null */
function webReadScale_(ss) {
  var sh = ss.getSheetByName('加碼追蹤');
  if (!sh || sh.getLastRow() < 2) return null;
  var v = sh.getDataRange().getDisplayValues();
  return { head: v[0], rows: v.slice(1).filter(function (r) { return r.join('') !== ''; }) };
}

function webDecide(week, platform, ad, suggestion, decision, note, budgetFrom, budgetTo, text) {
  requireWebRole_(['主管', '行銷']);
// text：行銷改過的建議文字（R28：AI 先寫、行銷看過再改）；沒改就是空白。只改說明文字，加碼／暫停的判斷仍照規則
  if (['採納', '不採納'].indexOf(decision) < 0) throw new Error('決定只能是「採納」或「不採納」');
  var lock = LockService.getDocumentLock();
  if (!lock.tryLock(10000)) throw new Error('有人正在記錄決定，請稍後再試');
  try {
    var ss = SpreadsheetApp.getActive();
    var key = week + '|' + platform + '|' + ad;
    var isAdjust = function (t) { return /加碼|暫停/.test(t); };
    var bf = Number(String(budgetFrom || '').replace(/[^0-9.]/g, '')), bt = Number(String(budgetTo || '').replace(/[^0-9.]/g, ''));
    if (decision === '採納' && /加碼/.test(suggestion)) {
      if (!(bf > 0) || !(bt > 0)) throw new Error('採納加碼請填原預算與新預算，之後連續兩天 CPA 偏高時要提醒調回原預算（R33）');
      var up = bt / bf - 1;
      if (up < 0.1 - 1e-9 || up > 0.15 + 1e-9) throw new Error('加碼幅度 ' + Math.round(up * 1000) / 10 + '%，逐字稿規則是小幅加碼一成到一成五（R32）');
    }
    if (decision === '採納' && isAdjust(suggestion)) {
      var dec = webReadDecisions_(ss), n = 0;
      Object.keys(dec).forEach(function (k) {
        var x = dec[k];
        if (k !== key && x.week === week && x.decision === '採納' && isAdjust(x.suggestion)) n++;
      });
      if (n >= WEB_DECIDE_MAX) {
        throw new Error('本週已採納 ' + n + ' 支加碼／暫停，已達上限 ' + WEB_DECIDE_MAX + ' 支（R34：一次不要同時調太多支，才看得出是哪一支的效果）。要採納這支，請先把其中一支改成不採納。');
      }
    }
    var sh = ss.getSheetByName(WEB_DECIDE_TAB);
    if (!sh) {
      sh = ss.insertSheet(WEB_DECIDE_TAB);
      sh.appendRow(['時間', '週期', '平台', '素材', '系統建議', '決定', '說明', '操作者', '原預算', '新預算', '行銷修改後建議']);
      sh.setFrozenRows(1);
      sh.getRange(1, 1, 1, 10).setFontWeight('bold').setBackground('#f3ece8');
    } else if (sh.getLastColumn() < 10) {
      sh.getRange(1, 9, 1, 2).setValues([['原預算', '新預算']]).setFontWeight('bold').setBackground('#f3ece8');
}
if (sh.getLastColumn() < 11) {
sh.getRange(1, 11).setValue('行銷修改後建議').setFontWeight('bold').setBackground('#f3ece8');
    }
    sh.appendRow([Utilities.formatDate(new Date(), 'Asia/Taipei', 'yyyy-MM-dd HH:mm'), week, platform, ad, suggestion,
                  decision, String(note || '').trim(), Session.getActiveUser().getEmail() || '',
                  decision === '採納' && bf > 0 ? bf : '', decision === '採納' && bt > 0 ? bt : '', String(text || '').trim()]);
    SpreadsheetApp.flush();
  } finally {
    lock.releaseLock();
  }
  // 只回傳決策紀錄（不重讀整頁），網頁就地更新，速度快很多
  return { decisions: webReadDecisions_(SpreadsheetApp.getActive()) };
}

/* ---------------- 優惠碼：整串可複製＋逐碼檢核（R10–R17） ---------------- */

var WEB_CODE_RE = /^lumi[0-9A-Za-z\u4e00-\u9fff]+$/; // 與 config/rules.toml [coupon].pattern 相同（R12）

/**
 * 本月「審核通過」且需要碼的活動 → 可直接貼進官網後台的整串碼（半形逗號）＋每碼設定＋檢核。
 * 只讀，不改任何分頁；官網後台沒有 API，碼由人貼進去（R17）。
 */
function webCoupons_(ss, campaigns, month, noCache) {
var sets = webCouponSettings_(month, noCache); // 系統產碼設定（含併用最慘毛利依據）
var green = webGreenMargin_(ss);
  // 歷史碼（R14）：「優惠規劃（參考）」的「代碼／前綴」
  var hist = [];
  var plan = ss.getSheetByName('優惠規劃（參考）');
  if (plan) {
    var pv = plan.getDataRange().getDisplayValues(), ph = -1;
    for (var i = 0; i < Math.min(pv.length, 10); i++) if (pv[i].indexOf('編號') >= 0) { ph = i; break; }
    if (ph >= 0) {
      var ci = pv[ph].indexOf('代碼／前綴'), ni = pv[ph].indexOf('優惠名稱'), ii = pv[ph].indexOf('編號');
      for (var r = ph + 1; r < pv.length; r++) {
        if (ci >= 0 && pv[r][ci]) hist.push({ code: String(pv[r][ci]).trim(), id: pv[r][ii], name: ni >= 0 ? pv[r][ni] : '' });
      }
    }
  }
  var rows = [], codes = [];
  var eligible = campaigns.filter(function (c) {
    return c.approved && (c.coupon.need || c.coupon.code);
  });
  var ownersByCode = Object.create(null);
  eligible.forEach(function (c) {
    if (c.coupon.code) (ownersByCode[c.coupon.code] || (ownersByCode[c.coupon.code] = [])).push(c);
  });
  eligible.forEach(function (c) {
    var code = c.coupon.code, checks = [], info = [];
    if (!code) {
      checks.push({ ok: false, t: '待產碼' });
    } else {
      checks.push(WEB_CODE_RE.test(code) ? { ok: true, t: '格式正確（lumi 開頭、無空格）' } : { ok: false, t: '格式不符：須 lumi 開頭、無空格，只能中文或半形英數（R12）' });
      var dup = hist.filter(function (h) { return h.code === code && String(h.id).trim() !== String(c.id).trim(); });
      checks.push(dup.length ? { ok: false, t: '與以前用過的碼重複：' + dup[0].id + ' ' + dup[0].name + '（R14）' } : { ok: true, t: '沒有和以前用過的碼重複' });
      var duplicates = ownersByCode[code].filter(function (other) { return other.id !== c.id; });
      if (duplicates.length) checks.push({ ok: false, t: '本月優惠碼重複：' + duplicates.map(function (other) { return other.id + ' ' + other.name; }).join('、') + '（R11 一碼一活動）' });
      var endTxt = c.endDate ? c.endDate + ' 23:59' : '';
      checks.push(endTxt && String(c.coupon.expire).slice(0, 16) === endTxt ? { ok: true, t: '到期＝活動結束日 23:59' } : { ok: false, t: (endTxt ? '到期時間應為 ' + endTxt : '缺少活動結束日') + '（R13）' });
webCouponRuleChecks_(checks, c, sets ? sets[code] : null, sets, month, green);
      var settings = sets && sets[code];
      if (settings && settings['備註']) info.push(String(settings['備註']));
      if (checks.every(function (check) { return check.ok; })) codes.push(code);
    }
    rows.push({ id: c.id, name: c.name, period: c.period, code: code, expire: c.coupon.expire, perCode: c.coupon.perCode,
                perMember: c.coupon.perMember, stack: c.coupon.stack, checks: checks, info: info });
  });
  return { month: month, paste: codes.join(','), rows: rows };
}

/* ---------------- 優惠碼：次數規則與可否併用依據（A-5，R15、R16） ---------------- */

// R15：每碼可用次數、每會員限用照活動類型帶出，與 config/rules.toml [coupon.limits] 相同
var WEB_CODE_LIMITS = { '活動碼': ['不限', '1'], 'KOC 碼': ['不限', '不限'], '生日碼': ['不限', '1（限壽星當月）'] };

/** 讀 GitHub 上 Python 產碼結果「優惠碼設定_<月>.xlsx」：{ 碼: {欄名: 值} }；讀不到回傳 null */
function webCouponSettings_(month, noCache) {
var cache = CacheService.getScriptCache(), key = 'web_codeset_' + month;
if (!noCache) { var hit = cache.get(key); if (hit) return JSON.parse(hit); }
var out = null;
try {
var url = 'https://raw.githubusercontent.com/' + WEB_REPO + '/' + WEB_BRANCH + '/outputs/' + encodeURIComponent('優惠碼設定_' + month + '.xlsx');
var r = UrlFetchApp.fetch(url, { muteHttpExceptions: true });
if (r.getResponseCode() === 200 && typeof readXlsx_ === 'function') {
var book = readXlsx_(r.getBlob());
var t = book['優惠碼設定'] || book[Object.keys(book)[0]] || [];
var head = (t[0] || []).map(function (h) { return String(h).trim(); });
out = {};
t.slice(1).forEach(function (row) {
var o = {};
head.forEach(function (h, j) { if (h) o[h] = row[j]; });
if (o['優惠碼']) out[String(o['優惠碼']).trim()] = o;
});
}
} catch (e) { console.warn('優惠碼設定：' + e.message); }
try { cache.put(key, JSON.stringify(out), WEB_CACHE_SEC); } catch (e) { /* 略過 */ }
return out;
}

/**
 * 逐字稿 4:12：可用次數、每人限用照活動規則帶出，不要手動填（R15）；
 * 逐字稿 4:28：每個碼能不能跟自動折扣一起用，要先算疊上去最慘剩多少毛利再決定（R16）。
 * 規則：併用最慘毛利 ≥ 綠燈門檻（預設 30%）才可併用；不併用也 < 0 → 會賠錢，不該產碼。
 */
function webCouponRuleChecks_(checks, c, set, sets, month, green) {
var pct = function (x) { return x === null ? '—' : (x * 100).toFixed(1) + '%'; };
var type = (set && set['類型']) || c.proposal.type || '';
var lim = WEB_CODE_LIMITS[type];
if (lim) {
var pc = String(c.coupon.perCode || '').trim(), pm = String(c.coupon.perMember || '').trim();
checks.push(pc === lim[0] && pm === lim[1]
? { ok: true, t: type + '規則：每碼可用 ' + lim[0] + '、每會員限用 ' + lim[1] + '（R15）' }
: { ok: false, t: type + '規則應為每碼可用 ' + lim[0] + '、每會員限用 ' + lim[1] + '，活動主檔目前是 ' + (pc || '空白') + '／' + (pm || '空白') + '（R15）' });
}
if (!set) {
checks.push({ ok: false, t: (sets ? '系統產碼設定裡沒有這個碼' : '讀不到系統產碼設定') + '（GitHub outputs/優惠碼設定_' + month + '.xlsx），可否併用沒有最慘毛利依據（R16）' });
return;
}
var sw = webPct_(set['併用最慘毛利率']), nw = webPct_(set['不併用最慘毛利率']);
var stack = String(c.coupon.stack || '').trim();
var overlapTxt = String(set['期間重疊的自動折扣'] || '').trim();
var expect = sw === null ? '' : (overlapTxt === '無' || sw >= green ? '可' : '不可');
if (nw !== null && nw < 0) checks.push({ ok: false, t: '即使不併用，最慘毛利 ' + pct(nw) + ' 仍會賠錢，這檔不該產碼（R06）' });
if (!expect) {
checks.push({ ok: false, t: '系統產碼設定沒有併用最慘毛利率，可否併用沒有依據（R16）' });
} else if (!stack) {
checks.push({ ok: false, t: '活動主檔「可否併用」是空白；併用最慘毛利 ' + pct(sw) + '，依規則應為「' + expect + '」（R16）' });
} else if (stack !== expect) {
checks.push({ ok: false, t: '可否併用應為「' + expect + '」：併用最慘毛利 ' + pct(sw) + (sw >= green ? '，達' : '，低於') + '綠燈 ' + pct(green) + '（R16）' });
} else {
checks.push({ ok: true, t: '可否併用＝' + stack + '：' + (set['判斷依據'] || '') + '；併用最慘毛利 ' + pct(sw) + (sw >= green ? '（≥ ' : '（< ') + pct(green) + ' 綠燈門檻）' +
(overlapTxt && overlapTxt !== '無' ? '；重疊的自動折扣：' + overlapTxt : '') + (set['併用最慘情境'] ? '；最慘情境：' + set['併用最慘情境'] : '') + '（R16）' });
}
}

function webPct_(v) {
if (v === '' || v === null || v === undefined) return null;
var m = String(v).match(/-?[\d.]+/);
if (!m) return null;
var x = Number(m[0]);
return String(v).indexOf('%') >= 0 || Math.abs(x) > 1 ? x / 100 : x;
}

/* ---------------- 人做決定：週報審閱完成，送出給主管 ----------------
 * 逐字稿 6:47「每週一早上我要出一份投廣週報給主管」、7:50「AI 先寫好，我看過再改」、
 * 9:39「主管只看最前面的重點跟調整建議」、11:06「整理、計算、通知…希望不用我自己來」。
 * 行銷把本週每支加碼／暫停都採納或不採納後，按一下：整理主管版摘要 → 記「週報送出紀錄」→ 呼叫 n8n「週報給主管」推 LINE。
 * 五樓電腦沒開時回傳摘要文字，讓行銷複製後自己用 LINE 傳。LINE 金鑰只放在 n8n，這裡不碰 LINE。
 */
var WEB_SEND_TAB = '週報送出紀錄';
var WEB_SEND_JOB = 'lumi-weekly-manager'; // n8n「週報給主管」流程的 webhook 路徑

/** 本週要決定的加碼／暫停（同儀表板「本週調整建議」）與目前的決定 */
function webWeekActions_(ss, week) {
var wk = webReadWeek_(ss), dec = webReadDecisions_(ss);
return wk.actions.filter(function (a) { return /^(加碼|暫停)$/.test(String(a.action).trim()); }).map(function (a) {
return { platform: a.platform, ad: a.ad, action: String(a.action).trim(), decision: dec[week + '|' + a.platform + '|' + a.ad] || null };
});
}

/** 投廣週報分頁【新增素材建議】的條數 */
function webWeekSuggestCount_(ss) {
var sh = ss.getSheetByName('投廣週報');
if (!sh) return 0;
var v = sh.getDataRange().getDisplayValues(), n = 0, on = false;
for (var i = 0; i < v.length; i++) {
var a = String(v[i][0]).trim();
if (/^【/.test(a)) { if (on) break; on = a === '【新增素材建議】'; continue; }
if (on && a && a !== '建議') n++;
if (on && !a) break;
}
return n;
}

/** 主管版 LINE 摘要：整體重點＋行銷採納的建議＋主管檢視連結 */
function webManagerSummary_(ss, week, acts) {
var wk = webReadWeek_(ss);
var get = function (re) { return wk.overall.filter(function (x) { return re.test(String(x.name)); })[0] || {}; };
var money = function (v) { var n = Number(String(v).replace(/[^0-9.\-]/g, '')); return String(v) === '' || isNaN(n) ? String(v) : '$' + n.toLocaleString('en-US'); };
var pick = function (a, b) { var x = get(a); return x.name ? x : get(b); };
var sp = pick(/導購.*花費/, /花費/), buy = pick(/導購.*購買數/, /購買數/), ro = pick(/導購.*ROAS/, /ROAS/); // 與網頁「投廣週報摘要」一致：用導購，不含加好友廣告
var lines = ['【投廣週報｜' + week + '】行銷已確認'];
lines.push('📊 花費 ' + money(sp.now) + '｜購買 ' + (buy.now || '') + ' 筆｜ROAS ' + (ro.now || '') + '（上週 ' + (ro.prev || '') + (ro.diff ? '，' + ro.diff : '') + '）');
var yes = acts.filter(function (a) { return a.decision.decision === '採納'; });
var no = acts.filter(function (a) { return a.decision.decision === '不採納'; });
lines.push('✅ 本週調整：');
if (!yes.length) lines.push('・本週不調整');
yes.forEach(function (a) {
var d = a.decision, up = /加碼/.test(a.action);
lines.push('・' + (up ? '⬆ 加碼 ' : '⏸ 暫停 ') + a.platform + ' ' + a.ad + (up && d.budgetFrom ? '（' + money(d.budgetFrom) + ' → ' + money(d.budgetTo) + '）' : ''));
});
if (no.length) lines.push('✖ 不採納：' + no.map(function (a) { return a.platform + ' ' + a.ad; }).join('、'));
var sug = webWeekSuggestCount_(ss);
if (sug) lines.push('💡 新增素材建議 ' + sug + ' 則');
var link = ScriptApp.getService().getUrl() + '?role=manager';
lines.push('👉 看完整重點：' + link);
return { text: lines.join('\n'), link: link };
}

/** 呼叫五樓電腦 n8n 的 webhook（金鑰同 Remote.gs：指令碼屬性 N8N_BASE、N8N_KEY） */
function webCallN8n_(job, payload) {
var props = PropertiesService.getScriptProperties(), base = props.getProperty('N8N_BASE'), key = props.getProperty('N8N_KEY');
if (!base || !key) return { ok: false, message: '指令碼屬性還沒設定 N8N_BASE、N8N_KEY' };
var res;
try {
res = UrlFetchApp.fetch(base.replace(/\/+$/, '') + '/webhook/' + job, {
method: 'post', contentType: 'application/json',
headers: { 'X-Lumi-Key': key, 'ngrok-skip-browser-warning': '1' },
payload: JSON.stringify(payload), muteHttpExceptions: true
});
} catch (e) {
return { ok: false, message: '五樓電腦連不到（' + e.message + '）' };
}
var code = res.getResponseCode(), body = res.getContentText().slice(0, 500);
if (code === 200) return { ok: true, message: '已用 LINE 送出給主管' };
if (/ERR_NGROK|ngrok/i.test(body) && !/webhook/i.test(body)) return { ok: false, message: '五樓電腦沒開（ngrok 連不到，' + code + '）' };
if (code === 401 || code === 403) return { ok: false, message: '金鑰不對（' + code + '），請檢查 N8N_KEY' };
if (code === 404) return { ok: false, message: '五樓電腦有開，但 n8n 還沒有啟用這個流程（' + job + '，404）' };
return { ok: false, message: '五樓電腦連不到（' + code + '）' };
}

/** 網頁按「審閱完成，送出給主管」 */
function webDesignImage(action, proposal, version, kind, image) {
  requireWebRole_(action === 'download' ? ['主管', '設計'] : ['設計']);
  if (!/^(download|upload|restore)$/.test(action) || !/^D[0-9]{6}$/.test(proposal) ||
      !/^v[0-9]+$/.test(version) || ['方圖', '直圖'].indexOf(kind) < 0) {
    throw new Error('活動或素材版本無效。請重新整理後再試。');
  }
  if (action === 'upload' && (typeof image !== 'string' || image.length > 6990508)) {
    throw new Error('圖片不得超過 5 MB。');
  }
  var props = PropertiesService.getScriptProperties();
  var base = props.getProperty('N8N_BASE'), key = props.getProperty('N8N_KEY');
  if (!base || !key) throw new Error('素材處理服務尚未設定。');
  var response = UrlFetchApp.fetch(base.replace(/\/+$/, '') + '/webhook/lumi-design-image', {
    method: 'post', contentType: 'application/json',
    headers: { 'X-Lumi-Key': key, 'ngrok-skip-browser-warning': '1' },
    payload: JSON.stringify({ action: action, proposal: proposal, version: version, kind: kind, image: image }),
    muteHttpExceptions: true
  });
  if (response.getResponseCode() !== 200) throw new Error('素材服務暫時無法處理，請稍後再試。');
  var result = JSON.parse(response.getContentText());
  if (result.statusCode !== 200) {
    var messages = {
      original_missing: '目前找不到可下載的原圖。',
      previous_image_missing: '這個尺寸沒有可還原的上一版。',
      image_too_large: '檔案或轉檔後的原圖不得超過 5 MB。',
      invalid_image: '請選擇可開啟的 PNG、JPEG 或 WebP 圖片。',
      unsupported_image_dimensions: '圖片必須是靜態圖，且尺寸不得超過 2400 萬像素。',
      approval_version_not_current: '活動的核准版本已變更，請重新整理再試。'
    };
    throw new Error(messages[(result.body || {}).error] || '素材未完成同步，請稍後再試。');
  }
  var body = result.body;
  if (action !== 'download' && body && /^[a-f0-9]{40}$/.test(body.commit) &&
      Number.isSafeInteger(body.revision) && body.revision > 0) {
    props.setProperty(webDesignCommitKey_('2026-12', proposal, version, kind),
      body.commit + ':V' + body.revision);
  }
  return body;
}

function webDesignCommitKey_(month, proposal, version, kind) {
  return ['design_image_commit', month, proposal, version, kind].join(':');
}

function webApplyDesignCommits_(data, month, verMap) {
  var props = PropertiesService.getScriptProperties();
  Object.keys(verMap || {}).forEach(function (id) {
    var version = verMap[id];
    ['方圖', '直圖'].forEach(function (kind) {
      var key = webDesignCommitKey_(month, id, version, kind);
      var reference = (props.getProperty(key) || '').split(':');
      var commit = reference[0], revision = /^V[1-9][0-9]*$/.test(reference[1] || '') ? reference[1] : '';
      // First restore recorded before the web app retained commit references.
      if (!commit && key === 'design_image_commit:2026-12:D261202:v1:方圖') {
        commit = '94c1100ef23dfb8539c3cce8e94522ff1b26a709';
      }
      if (!/^[a-f0-9]{40}$/.test(commit || '')) return;
      var files = data.files[id] || (data.files[id] = {});
      var versions = data.vers[id] || (data.vers[id] = { cur: version, of: {} });
      files[kind] = 'https://raw.githubusercontent.com/' + WEB_REPO + '/' + commit + '/' +
        encodeURI('outputs/素材_' + month + '/成品/' + id + '_' + version + '_' + kind + (revision ? '_' + revision : '') + '.png');
      versions.of[kind] = version;
      if (!versions.image) versions.image = {};
      versions.image[kind] = revision || 'V1';
    });
  });
  return data;
}

function webSendToManager(week) {
  requireWebRole_(['主管', '行銷']);
var lock = LockService.getDocumentLock();
if (!lock.tryLock(10000)) throw new Error('有人正在送出，請稍後再試');
try {
var ss = SpreadsheetApp.getActive();
week = String(week || '').trim();
var acts = webWeekActions_(ss, week);
if (!acts.length) throw new Error('本週沒有加碼／暫停建議可送出');
var pending = acts.filter(function (a) { return !a.decision; });
if (pending.length) throw new Error('還有 ' + pending.length + ' 支沒決定：' + pending.map(function (a) { return a.platform + ' ' + a.ad; }).join('、') + '。每支加碼／暫停都要採納或不採納，才能送出給主管（逐字稿 7:50）');
var s = webManagerSummary_(ss, week, acts);
var r = webCallN8n_(WEB_SEND_JOB, { source: 'apps-script', week: week, text: s.text, link: s.link });
var now = Utilities.formatDate(new Date(), 'Asia/Taipei', 'yyyy-MM-dd HH:mm');
webTab_(ss, WEB_SEND_TAB, ['時間', '週期', '狀態', '內容', '說明', '操作者'])
.appendRow([now, week, r.ok ? '已送出' : '未送出（請手動轉傳）', s.text, r.message, Session.getActiveUser().getEmail() || '']);
SpreadsheetApp.flush();
return { sent: r.ok, message: r.message, text: s.text, link: s.link, time: now, weekSend: webReadWeekSend_(ss) };
} finally {
lock.releaseLock();
}
}

/** 「週報送出紀錄」：同一週以最後一筆為準 */
function webReadWeekSend_(ss) {
var sh = ss.getSheetByName(WEB_SEND_TAB), out = {};
if (!sh || sh.getLastRow() < 2) return out;
sh.getRange(2, 1, sh.getLastRow() - 1, 3).getDisplayValues().forEach(function (r) { out[r[1]] = { time: r[0], status: r[2] }; });
return out;
}

/* ---------------- 人做決定：改短影音腳本、改文案（R20–R25） ---------------- */

var WEB_SCRIPT_TAB = '腳本修改紀錄';
var WEB_COPY_TAB = '文案修改紀錄';
var WEB_SHORT_ITEMS = ['標題', '標語']; // 太短放不下碼的項目（同 creative_gen.py 的 SHORT_ITEMS）

/** 腳本：試算表有修改紀錄就用它（標註來源與版本），否則用 GitHub 的 AI 初稿 */
function webMergeScript_(gh, ed, r) {
  var ver = String(r['核准版本'] || r['送審版本'] || '').trim();
  if (ed) {
    return { status: ed.status, rows: ed.rows, url: gh ? gh.url : '', source: '試算表', time: ed.time,
             note: ed.note, stale: !!(ed.version && ver && ed.version !== ver), editedVersion: ed.version };
  }
  if (gh) { gh.source = 'AI 初稿（GitHub）'; return gh; }
  return null;
}

/** 文案：逐則用試算表最新修改蓋過 AI 初稿；試算表有、初稿沒有的也列出 */
function webMergeCopy_(id, list, edits, r) {
  var ver = String(r['核准版本'] || r['送審版本'] || '').trim(), seen = {};
  var out = list.map(function (x) {
    var e = edits[id + '|' + x.platform + '|' + x.item];
    seen[x.platform + '|' + x.item] = 1;
    return e ? { platform: x.platform, item: x.item, text: e.text, edited: e.time, stale: !!(e.version && ver && e.version !== ver), ai: x.text }
             : { platform: x.platform, item: x.item, text: x.text };
  });
  Object.keys(edits).forEach(function (k) {
    var e = edits[k];
    if (k.indexOf(id + '|') === 0 && !seen[e.platform + '|' + e.item]) out.push({ platform: e.platform, item: e.item, text: e.text, edited: e.time });
  });
  return out;
}

function webTab_(ss, name, head) {
  var sh = ss.getSheetByName(name);
  if (!sh) {
    sh = ss.insertSheet(name);
    sh.appendRow(head);
    sh.setFrozenRows(1);
    sh.getRange(1, 1, 1, head.length).setFontWeight('bold').setBackground('#f3ece8');
  }
  return sh;
}

/** 讀修改紀錄：同一個 key 以最後一筆為準 */
function webReadEdits_(ss) {
  var out = { scripts: {}, copy: {} };
  var a = ss.getSheetByName(WEB_SCRIPT_TAB);
  if (a && a.getLastRow() > 1) a.getRange(2, 1, a.getLastRow() - 1, 7).getDisplayValues().forEach(function (r) {
    var rows = []; try { rows = JSON.parse(r[4]); } catch (e) {}
    out.scripts[r[1]] = { time: r[0], version: r[2], status: r[3], rows: rows, note: r[5], by: r[6] };
  });
  var b = ss.getSheetByName(WEB_COPY_TAB);
  if (b && b.getLastRow() > 1) b.getRange(2, 1, b.getLastRow() - 1, 7).getDisplayValues().forEach(function (r) {
    out.copy[r[1] + '|' + r[3] + '|' + r[4]] = { time: r[0], version: r[2], platform: r[3], item: r[4], text: r[5], by: r[6] };
  });
  return out;
}

function webFindCampaign_(ss, id) {
  var m = webReadMaster_(ss).filter(function (r) { return String(r['活動編號']) === id; })[0];
  if (!m) throw new Error('活動主檔找不到 ' + id);
  if (m['審核狀態'] !== '審核通過') throw new Error(id + ' 還沒審核通過，不能改文案或腳本（R08）');
  return { code: String(m['優惠碼'] || '').trim(), version: String(m['核准版本'] || m['送審版本'] || '').trim() };
}

function webSecs_(t) {
  var m = String(t || '').match(/(\d+(?:\.\d+)?)\s*[–\-~～]\s*(\d+(?:\.\d+)?)/);
  return m ? [Number(m[1]), Number(m[2])] : null;
}

/**
 * 網頁儲存短影音腳本。confirm＝true 時檢查 R24（15–30 秒）、R22（字幕要出現優惠碼），通過才標「已確認」。
 * rows：[{sec, scene, voice, caption}]
 */
function webSaveScript(id, rows, confirm, note) {
  requireWebRole_(confirm ? ['主管', '行銷'] : null);
  var lock = LockService.getDocumentLock();
  if (!lock.tryLock(10000)) throw new Error('有人正在儲存，請稍後再試');
  try {
    var ss = SpreadsheetApp.getActive();
    var c = webFindCampaign_(ss, id);
    rows = (rows || []).map(function (x) {
      return { sec: String(x.sec || '').trim(), scene: String(x.scene || '').trim(), voice: String(x.voice || '').trim(), caption: String(x.caption || '').trim() };
    }).filter(function (x) { return x.sec || x.scene || x.voice || x.caption; });
    if (!rows.length) throw new Error('腳本是空的');
    var bad = rows.filter(function (x) { return !webSecs_(x.sec); });
    if (bad.length) throw new Error('秒數格式要像「0–3」：' + bad.map(function (x) { return x.sec || '（空白）'; }).join('、'));
    if (confirm) {
      var end = Math.max.apply(null, rows.map(function (x) { return webSecs_(x.sec)[1]; }));
      if (end < 15 || end > 30) throw new Error('腳本總長 ' + end + ' 秒，需要 15–30 秒（R24）');
      if (c.code && !rows.some(function (x) { return x.caption.indexOf(c.code) >= 0; })) {
        throw new Error('短影音字幕沒有出現優惠碼「' + c.code + '」，碼要清楚出現在畫面上（R22）');
      }
    }
    webTab_(ss, WEB_SCRIPT_TAB, ['時間', '活動編號', '提案版本', '狀態', '分鏡（JSON）', '說明', '操作者'])
      .appendRow([Utilities.formatDate(new Date(), 'Asia/Taipei', 'yyyy-MM-dd HH:mm'), id, c.version,
                  confirm ? '已確認' : '待確認', JSON.stringify(rows), String(note || '').trim(), Session.getActiveUser().getEmail() || '']);
    SpreadsheetApp.flush();
  } finally {
    lock.releaseLock();
  }
  var out = webGetData(false, false);
  if (confirm) {
    // 行銷確認腳本後立刻叫 n8n lumi 07 做一次檢查：重產短影音 → 同步 GitHub → LINE 通知設計（R24）；每 15 分鐘的例行檢查照舊
    var r = webCallN8n_('lumi-07-script', { source: 'apps-script', proposal: id });
    out.scriptNotice = { ok: r.ok, message: r.ok ? '已確認腳本，系統正在重做短影音，約 1 分鐘後會 LINE 通知設計檢查' : r.message };
  }
  return out;
}

/** 網頁儲存一則文案。需要碼的活動，除了搜尋標題、橫幅標語之外都要寫出碼（R22）。 */
function webSaveCopy(id, platform, item, text) {
  requireWebRole_();
  text = String(text || '').trim();
  if (!text) throw new Error('文案是空的');
  var lock = LockService.getDocumentLock();
  if (!lock.tryLock(10000)) throw new Error('有人正在儲存，請稍後再試');
  try {
    var ss = SpreadsheetApp.getActive();
    var c = webFindCampaign_(ss, id);
    var short = WEB_SHORT_ITEMS.some(function (k) { return String(item).indexOf(k) >= 0; });
    if (c.code && !short && text.indexOf(c.code) < 0) {
      throw new Error(platform + '「' + item + '」沒有寫出優惠碼「' + c.code + '」（R22）');
    }
    webTab_(ss, WEB_COPY_TAB, ['時間', '活動編號', '提案版本', '平台', '項目', '內容', '操作者'])
      .appendRow([Utilities.formatDate(new Date(), 'Asia/Taipei', 'yyyy-MM-dd HH:mm'), id, c.version, platform, item, text,
                  Session.getActiveUser().getEmail() || '']);
    SpreadsheetApp.flush();
  } finally {
    lock.releaseLock();
  }
  return webGetData(false, false);
}

/** 最慘毛利綠燈門檻（「儀表板設定」分頁，預設 30%），網頁送審時提醒黃燈用 */
function webGreenMargin_(ss) {
  var sh = ss.getSheetByName('儀表板設定'), g = 0.3;
  if (sh) sh.getDataRange().getValues().forEach(function (r) {
    if (String(r[0]).trim() === '最慘毛利綠燈門檻' && r[1] !== '' && r[1] !== null) {
      var x = Number(String(r[1]).replace('%', ''));
      if (!isNaN(x)) g = x > 1 ? x / 100 : x;
    }
  });
  return g;
}

/* ---------------- 試算表 ---------------- */

function webToday_(ss) {
  var sh = ss.getSheetByName('儀表板設定');
  var t = null;
  if (sh) sh.getDataRange().getValues().forEach(function (r) {
    if (String(r[0]).trim() === '今天（空白＝實際日期）' && r[1]) t = r[1];
  });
  var d = t instanceof Date ? t : (t ? new Date(t) : new Date());
  return new Date(d.getFullYear(), d.getMonth(), d.getDate());
}

function webReadMaster_(ss) {
  var sh = ss.getSheetByName('活動主檔');
  if (!sh) return [];
  var v = sh.getDataRange().getValues();
  var dv = sh.getDataRange().getDisplayValues(); // 文字欄位照試算表顯示，避免時區差
  var h = -1;
  for (var i = 0; i < Math.min(v.length, 20); i++) {
    if (v[i].some(function (c) { return String(c).trim() === '活動編號'; })) { h = i; break; }
  }
  if (h < 0) return [];
  var head = v[h].map(function (c) { return String(c).trim(); });
  // 標題列沒寫名稱的兩欄是開始日、結束日（緊接在活動名稱後）
  var nameCol = head.indexOf('活動名稱');
  if (nameCol >= 0 && !head[nameCol + 1]) head[nameCol + 1] = '開始日';
  if (nameCol >= 0 && !head[nameCol + 2]) head[nameCol + 2] = '結束日';
  var platCol = head.indexOf('投放平台');
  if (platCol >= 0 && !head[platCol + 1]) head[platCol + 1] = '試算最低毛利';
  var codeCol = head.indexOf('優惠碼');
  if (codeCol >= 0 && !head[codeCol + 1]) head[codeCol + 1] = '到期時間';
  // 毛利欄名稱可能是「試算最低毛利」或「試算最低毛利率」，統一成一個名稱
  head = head.map(function (n) { return /最低毛利|最慘毛利/.test(n) ? '試算最低毛利' : n; });
  var out = [];
  for (var r = h + 1; r < v.length; r++) {
    var o = {};
    o.__d = {};
    head.forEach(function (name, j) { if (name && !(name in o)) { o[name] = v[r][j]; o.__d[name] = dv[r][j]; } });
    if (!String(o['活動編號'] || '').trim()) continue;
    if (o['試算最低毛利'] !== '' && typeof o['試算最低毛利'] === 'number') {
      o['試算最低毛利'] = (o['試算最低毛利'] * 100).toFixed(1) + '%';
    }
    out.push(o);
  }
  return out;
}

function webReadWeek_(ss) {
  var sh = ss.getSheetByName('投廣週報');
  var res = { title: '', overall: [], actions: [], detail: [], detailHead: [], platHead: [], plat: [] };
  if (!sh) return res;
  var v = sh.getDataRange().getDisplayValues();
  res.title = String(v[0][0] || '');
  for (var i = 0; i < v.length; i++) {
    var a = String(v[i][0]).trim();
    if (a === '指標' && !res.overall.length) {
      for (var r = i + 1; r < v.length && String(v[r][0]).trim() && String(v[r][0]).indexOf('【') !== 0; r++) {
        res.overall.push({ name: v[r][0], now: v[r][1], prev: v[r][2], diff: v[r][3] });
      }
    }
    if (a === '【各平台】' && !res.plat.length) { // 網頁畫「各平台 ROAS」圖用（逐字稿 7:19）
      res.platHead = v[i + 1].map(function (c) { return String(c).trim(); });
      for (var q = i + 2; q < v.length && String(v[q][0]).trim() && String(v[q][0]).indexOf('【') !== 0; q++) res.plat.push(v[q].slice(0, res.platHead.length));
    }
    if (a === '【素材明細】') {
      var head = v[i + 1].map(function (c) { return String(c).trim(); });
      var ci = function (n) { return head.indexOf(n); };
      res.detailHead = head; // 全部素材明細給行銷看（逐字稿 9:39、7:50）
      for (var k = i + 2; k < v.length && String(v[k][0]).trim() && String(v[k][0]).indexOf('【') !== 0; k++) {
        res.detail.push(v[k].slice(0, head.length));
        var act = v[k][ci('建議')];
        if (/加碼|暫停|需觀察/.test(act)) {
          res.actions.push({ platform: v[k][ci('平台')], ad: v[k][ci('素材')], action: act, why: v[k][ci('數據依據與條件')] });
        }
      }
    }
  }
  return res;
}

function webCouponMonth_(now, override) {
  var month = String(override || '').trim();
  return /^\d{4}-(0[1-9]|1[0-2])$/.test(month) ? month : Utilities.formatDate(now, 'Asia/Taipei', 'yyyy-MM');
}

function webMonth_(master) {
  for (var i = 0; i < master.length; i++) {
    var d = webDate_(master[i]['開始日']);
    if (d) return Utilities.formatDate(d, 'Asia/Taipei', 'yyyy-MM');
  }
  return Utilities.formatDate(new Date(), 'Asia/Taipei', 'yyyy-MM');
}

/* ---------------- GitHub（系統產出） ---------------- */

function webGithub_(month, noCache, verMap) {
  var cache = CacheService.getScriptCache();
  var key = 'web_gh_' + month + '_' + Object.keys(verMap || {}).sort().map(function (k) { return k + verMap[k]; }).join('');
  if (!noCache) {
    var hit = cache.get(key);
    if (hit) return webApplyDesignCommits_(JSON.parse(hit), month, verMap);
  }
  var res = { proposals: {}, files: {}, vers: {}, scripts: {}, copy: {}, error: '' };
  var raw = 'https://raw.githubusercontent.com/' + WEB_REPO + '/' + WEB_BRANCH + '/';
  var dir = 'outputs/素材_' + month + '/';
  try {
    // 提案明細（系統產出、含主管核准結果）
    var csv = webFetch_(raw + encodeURI('data/提案_' + month + '_AI草稿.csv'));
    if (csv) {
      var rows = Utilities.parseCsv(csv.replace(/^﻿/, ''));
      var head = rows[0];
      rows.slice(1).forEach(function (row) {
        var o = {};
        head.forEach(function (h, j) { o[h] = row[j]; });
        if (o['提案編號']) res.proposals[o['提案編號']] = o;
      });
    }
    // 素材成品（方圖、直圖、短影音）：依檔名規則直接檢查 raw 檔是否存在
    // （不用 GitHub API，避免 Google 伺服器共用 IP 被限流）
    Object.keys(res.proposals).forEach(function (id) {
      var found = {};
      var cur = (verMap && verMap[id]) || '', n = Number(String(cur).replace(/\D/g, '')) || 0, vers = {};
[['方圖', ['png', 'jpg']], ['直圖', ['png', 'jpg']], ['短影音_有聲', ['mp4']], ['短影音', ['mp4']]].forEach(function (k) {
// R05 素材綁核准版本：先找「編號_核准版本_」的檔；沒有就往前找舊版本號（＝舊版素材）；都沒有才用沒版本號的舊檔名
var tries = [];
for (var v = n; v >= 1; v--) tries.push(['v' + v, id + '_v' + v + '_' + k[0]]);
tries.push(['', id + '_' + k[0]]);
for (var t = 0; t < tries.length && !found[k[0]]; t++) {
for (var i = 0; i < k[1].length; i++) {
var url = raw + encodeURI(dir + '成品/' + tries[t][1] + '.' + k[1][i]);
if (webExists_(url)) { found[k[0]] = url; vers[k[0]] = tries[t][0]; break; }
}
}
});
if (Object.keys(found).length) { res.files[id] = found; res.vers[id] = { cur: cur, of: vers }; }
    });
    // 短影音腳本（R24：行銷確認後才做影片）
    Object.keys(res.proposals).forEach(function (id) {
      var md = webFetch_(raw + encodeURI(dir + '腳本_' + id + '.md'));
      if (!md) return;
      var st = (md.match(/狀態：(\S+)/) || [])[1] || '';
      var table = md.split('\n').filter(function (l) { return /^\|\s*\d/.test(l); }).map(function (l) {
        var c = l.split('|').map(function (s) { return s.trim(); });
        return { sec: c[1], scene: c[2], voice: c[3], caption: c[4] };
      });
      res.scripts[id] = { status: st, rows: table, url: 'https://github.com/' + WEB_REPO + '/blob/' + WEB_BRANCH + '/' + encodeURI(dir + '腳本_' + id + '.md') };
    });
    // 文案：優先讀行銷改過的 Excel，讀不到才用 AI 原始版
    var copy = webReadCopyXlsx_(raw + encodeURI(dir + '文案_' + month + '.xlsx'));
    if (!copy) {
      var js = webFetch_(raw + encodeURI(dir + '素材_AI回應_' + month + '.json'));
      copy = {};
      if (js) JSON.parse(js)['素材'].forEach(function (x) {
        copy[x['提案編號']] = (x['文案'] || []).map(function (c) { return { platform: c['平台'], item: c['項目'], text: c['內容'] }; });
      });
    }
    res.copy = copy;
  } catch (e) {
    res.error = '讀取 GitHub 失敗：' + e.message;
  }
  try { cache.put(key, JSON.stringify(res), WEB_CACHE_SEC); } catch (e) { /* 超過快取大小就不快取 */ }
  return webApplyDesignCommits_(res, month, verMap);
}

function webExists_(url) {
  var r = UrlFetchApp.fetch(url, { muteHttpExceptions: true, headers: { Range: 'bytes=0-0' } });
  var c = r.getResponseCode();
  return c === 200 || c === 206;
}

function webFetch_(url) {
  var r = UrlFetchApp.fetch(url, { muteHttpExceptions: true, headers: { 'User-Agent': 'lumi-webapp' } });
  return r.getResponseCode() === 200 ? r.getContentText('UTF-8') : '';
}

/** 讀文案 Excel（第一個工作表；欄位：提案、平台、項目、內容） */
function webReadCopyXlsx_(url) {
  var r = UrlFetchApp.fetch(url, { muteHttpExceptions: true });
  if (r.getResponseCode() !== 200) return null;
  var parts = Utilities.unzip(r.getBlob().setContentType('application/zip'));
  var get = function (n) {
    for (var i = 0; i < parts.length; i++) if (parts[i].getName() === n) return parts[i].getDataAsString('UTF-8');
    return '';
  };
  var shared = [];
  var ssx = get('xl/sharedStrings.xml');
  if (ssx) {
    var sns = XmlService.getNamespace('http://schemas.openxmlformats.org/spreadsheetml/2006/main');
    XmlService.parse(ssx).getRootElement().getChildren('si', sns).forEach(function (si) {
      shared.push(webAllText_(si));
    });
  }
  var xml = get('xl/worksheets/sheet1.xml');
  if (!xml) return null;
  var ns = XmlService.getNamespace('http://schemas.openxmlformats.org/spreadsheetml/2006/main');
  var data = XmlService.parse(xml).getRootElement().getChild('sheetData', ns);
  var table = data.getChildren('row', ns).map(function (row) {
    var out = [];
    row.getChildren('c', ns).forEach(function (c) {
      var col = String(c.getAttribute('r').getValue()).replace(/\d+/g, '');
      var idx = 0;
      for (var k = 0; k < col.length; k++) idx = idx * 26 + (col.charCodeAt(k) - 64);
      var t = c.getAttribute('t') ? c.getAttribute('t').getValue() : '';
      var val = '';
      if (t === 'inlineStr') val = webAllText_(c);
      else {
        var vEl = c.getChild('v', ns);
        val = vEl ? vEl.getText() : '';
        if (t === 's') val = shared[Number(val)] || '';
      }
      out[idx - 1] = val;
    });
    return out;
  });
  if (!table.length) return null;
  var head = table[0];
  var col = function (n) { return head.indexOf(n); };
  if (col('提案') < 0 || col('內容') < 0) return null;
  var res = {};
  table.slice(1).forEach(function (row) {
    var id = row[col('提案')];
    if (!id) return;
    (res[id] = res[id] || []).push({ platform: row[col('平台')] || '', item: row[col('項目')] || '', text: row[col('內容')] || '' });
  });
  return res;
}

function webAllText_(el) {
  var s = '';
  el.getDescendants().forEach(function (d) {
    if (d.getType() === XmlService.ContentTypes.TEXT) s += d.asText().getText();
  });
  return s;
}

/* ---------------- 小工具 ---------------- */

function webDate_(v) {
  if (v instanceof Date) return new Date(v.getFullYear(), v.getMonth(), v.getDate());
  if (!v) return null;
  var d = new Date(String(v).replace(/\//g, '-') + 'T00:00:00');
  return isNaN(d) ? null : d;
}
function webMD_(d) { return d ? (d.getMonth() + 1) + '/' + d.getDate() : ''; }
function webDays_(a, b) { return Math.round((b - a) / 86400000); }
function webText_(v) {
  if (v instanceof Date) return Utilities.formatDate(v, 'Asia/Taipei', 'yyyy-MM-dd HH:mm').replace(' 00:00', '');
  return v === null || v === undefined ? '' : String(v);
}


/* ---------------- 設計確認素材（R25）：網頁按鈕寫回活動主檔，n8n lumi 07 接著用 LINE 通知行銷選發佈時間 ---------------- */
var WEB_MATERIAL_STATES = { '設計已確認': ['設計'] };

function webSetMaterialStatus(id, status) {
  var allowed = WEB_MATERIAL_STATES[status];
  if (!allowed) throw new Error('不支援的素材狀態：' + status);
  requireWebRole_(allowed);
  var lock = LockService.getDocumentLock();
  if (!lock.tryLock(10000)) throw new Error('有人正在更新活動主檔，請稍後再試');
  try {
    var ss = SpreadsheetApp.getActive();
    var sh = ss.getSheetByName('活動主檔');
    var v = sh.getDataRange().getDisplayValues();
    var h = -1;
    for (var i = 0; i < Math.min(v.length, 20); i++) {
      if (v[i].some(function (c) { return String(c).trim() === '活動編號'; })) { h = i; break; }
    }
    if (h < 0) throw new Error('活動主檔找不到「活動編號」標題列');
    var head = v[h].map(function (c) { return String(c).trim(); });
    var col = function (n) {
      var j = head.indexOf(n);
      if (j < 0) throw new Error('活動主檔缺少欄位：' + n);
      return j + 1;
    };
    var r = -1;
    for (var k = h + 1; k < v.length; k++) if (String(v[k][col('活動編號') - 1]).trim() === id) { r = k; break; }
    if (r < 0) throw new Error('活動主檔找不到 ' + id);
    if (String(v[r][col('審核狀態') - 1]).trim() !== '審核通過') throw new Error(id + ' 還沒審核通過，不能確認素材（R08）');
    sh.getRange(r + 1, col('素材狀態')).setValue(status);
    if (status === '設計已確認') sh.getRange(r + 1, col('製作放行')).setValue('可交付');
    SpreadsheetApp.flush();
  } finally {
    lock.releaseLock();
  }
  return webGetData(false, false);
}

/* ---------------- 提案簡報（企業回饋：主管審案習慣看簡報） ----------------
 * 行銷按「送審」時產生一份橫式（16:9）Google 簡報，4 頁：封面、提案重點、毛利試算、時程與素材。
 * 只分享給主管帳號（檢視權限、不寄通知信）；簡報只供閱讀，要改就在 LINE 按「要修改／退回」。
 * 第一次使用要由專案擁有者在編輯器執行 lumiAuthorizeDeck() 授權（建立簡報、雲端硬碟）。
 */
var DECK_MANAGER_EMAIL = 'linnnj.pan@gmail.com';
var DECK_FOLDER = 'lumi 提案簡報';
var DECK_W = 720, DECK_H = 405; // 16:9（點），Google 簡報預設尺寸

/** 測試：只產生 D261203 的提案簡報並印出連結（不推 LINE） */
function lumiTestDeck() {
  var u = webMakeDeck_('D261203');
  Logger.log(u);
  return u;
}

/** 第一次使用：在編輯器選這個函式按「執行」，依畫面完成授權（會建立並刪掉一份測試簡報） */
function lumiAuthorizeDeck() {
  var p = SlidesApp.create('lumi 授權測試（可刪）');
  DriveApp.getFileById(p.getId()).setTrashed(true);
  return '授權完成';
}

function webMakeDeck_(id) {
  var d = webGetData(false, false);
  var c = (d.campaigns || []).filter(function (x) { return x.id === id; })[0];
  if (!c) throw new Error('找不到 ' + id);
  var ver = c.review.version || 'v1';
  var p = SlidesApp.create(id + ' ' + c.name + '｜提案簡報 ' + ver);
  var s = p.getSlides();
  var today = Utilities.formatDate(new Date(), 'Asia/Taipei', 'yyyy-MM-dd');
  webDeckCover_(p.appendSlide(SlidesApp.PredefinedLayout.BLANK), c, ver, today);
  webDeckWhy_(p.appendSlide(SlidesApp.PredefinedLayout.BLANK), c);
  webDeckMargin_(p.appendSlide(SlidesApp.PredefinedLayout.BLANK), c);
  webDeckPlan_(p.appendSlide(SlidesApp.PredefinedLayout.BLANK), c, d.campaigns || []);
  for (var i = s.length - 1; i >= 0; i--) s[i].remove(); // 刪掉新簡報自帶的標題頁
  p.saveAndClose();
  var file = DriveApp.getFileById(p.getId());
  var folders = DriveApp.getFoldersByName(DECK_FOLDER);
  var folder = folders.hasNext() ? folders.next() : DriveApp.createFolder(DECK_FOLDER);
  file.moveTo(folder);
  webDeckShare_(p.getId(), DECK_MANAGER_EMAIL);
  // LINE 內建瀏覽器多半沒登入 Google → 用外部瀏覽器開（主管帳號才看得到）
  return 'https://docs.google.com/presentation/d/' + p.getId() + '/present?openExternalBrowser=1';
}

/** 只給主管檢視權限，不寄通知信 */
function webDeckShare_(fileId, email) {
  var res = UrlFetchApp.fetch('https://www.googleapis.com/drive/v3/files/' + fileId +
    '/permissions?sendNotificationEmail=false', {
    method: 'post', contentType: 'application/json', muteHttpExceptions: true,
    headers: { Authorization: 'Bearer ' + ScriptApp.getOAuthToken() },
    payload: JSON.stringify({ role: 'reader', type: 'user', emailAddress: email })
  });
  if (res.getResponseCode() >= 300) throw new Error('分享簡報失敗：' + res.getContentText().slice(0, 200));
}

var DECK_FONT = 'Noto Sans TC';
function webDeckText_(slide, str, x, y, w, h, size, color, bold, align) {
  var b = slide.insertTextBox(String(str), x, y, w, h);
  var st = b.getText().getTextStyle();
  st.setFontFamily(DECK_FONT).setFontSize(size).setForegroundColor(color || '#2b2522').setBold(!!bold);
  if (align) b.getText().getParagraphStyle().setParagraphAlignment(align);
  b.setContentAlignment(SlidesApp.ContentAlignment.TOP);
  return b;
}
function webDeckBox_(slide, x, y, w, h, fill, line) {
  var r = slide.insertShape(SlidesApp.ShapeType.ROUND_RECTANGLE, x, y, w, h);
  r.getFill().setSolidFill(fill);
  if (line) r.getBorder().getLineFill().setSolidFill(line); else r.getBorder().setTransparent();
  return r;
}
function webDeckFoot_(slide, left, page) {
  webDeckText_(slide, left, 40, DECK_H - 30, 420, 20, 8, '#9a918a');
  webDeckText_(slide, page + ' / 4', DECK_W - 100, DECK_H - 30, 60, 20, 8, '#9a918a', false, SlidesApp.ParagraphAlignment.END);
}
function webDeckTitle_(slide, str) { webDeckText_(slide, str, 40, 24, DECK_W - 80, 40, 20, '#8e5a6b', true); }
function webDeckLight_(c) {
  var l = c.proposal.light || '', m = c.proposal.worstMargin || '';
  return { text: '最慘毛利 ' + m + (l ? '｜' + l : ''),
           fill: /紅/.test(l) ? '#fbe3e0' : /黃/.test(l) ? '#fbf1d6' : '#e3f1e8',
           color: /紅/.test(l) ? '#c0392b' : /黃/.test(l) ? '#a07800' : '#1e7a46' };
}

function webDeckCover_(s, c, ver, today) {
  s.getBackground().setSolidFill('#0B132B');
  webDeckText_(s, '12 月活動提案｜' + c.id + '｜送審 ' + ver, 48, 60, DECK_W - 96, 22, 11, '#FFD700');
  webDeckText_(s, c.name, 48, 88, DECK_W - 96, 56, 32, '#ffffff', true);
  webDeckText_(s, c.offer, 48, 150, DECK_W - 96, 34, 17, '#ffffff');
  var chips = [c.period, c.audience || '全會員', String(c.platforms || '').replace(/[、;；]/g, '・')], x = 48;
  chips.forEach(function (t) {
    var w = Math.min(240, 30 + String(t).length * 13);
    webDeckBox_(s, x, 214, w, 30, '#1c2541', '#5b6386');
    webDeckText_(s, t, x + 10, 220, w - 16, 22, 12, '#ffffff'); x += w + 10;
  });
  var L = webDeckLight_(c), lw = 30 + L.text.length * 13;
  webDeckBox_(s, 48, 256, lw, 32, L.fill, L.color);
  webDeckText_(s, L.text, 58, 263, lw - 16, 22, 13, L.color, true);
  webDeckText_(s, 'lumi 提案系統自動產生', 48, DECK_H - 30, 240, 20, 8, '#9aa3b8');
  webDeckText_(s, today + ' 送審', DECK_W - 188, DECK_H - 30, 140, 20, 8, '#9aa3b8', false, SlidesApp.ParagraphAlignment.END);
}

function webDeckWhy_(s, c) {
  webDeckTitle_(s, '為什麼做這檔');
  var parts = String(c.proposal.basis || '').split(/。/).map(function (x) { return x.trim(); }).filter(String).slice(0, 3);
  if (!parts.length) parts = ['（提案未填發想依據）'];
  webDeckText_(s, parts.map(function (x) { return '•  ' + x + '。'; }).join('\n'), 40, 74, DECK_W - 80, 170, 13, '#2b2522');
  var kv = [['主標', c.proposal.title], ['副標', c.proposal.subtitle], ['門檻', c.proposal.threshold]].filter(function (x) { return x[1]; });
  var y = 262;
  kv.forEach(function (x) {
    webDeckText_(s, x[0], 40, y, 70, 22, 12, '#888888');
    webDeckText_(s, x[1], 120, y, DECK_W - 160, 22, 12, '#2b2522'); y += 26;
  });
  webDeckFoot_(s, '資料：提案 AI 草稿、10/1–11/27 訂單', 2);
}

function webDeckMargin_(s, c) {
  var L = webDeckLight_(c), combos = c.proposal.combos || [];
  webDeckTitle_(s, '毛利試算：最慘疊加 ' + (c.proposal.worstMargin || '—'));
  if (combos.length) {
    var t = s.insertTable(combos.length + 1, 4, 40, 70, DECK_W - 80, 30 * (combos.length + 1));
    var head = ['建議組合', '原價', '實付', '毛利率'];
    head.forEach(function (h0, j) { t.getCell(0, j).getText().setText(h0); });
    combos.forEach(function (k, i) {
      [String(k.name).split(/[：:]/)[0], k.orig ? webDeckMoney_(k.orig) : '—', webDeckMoney_(k.pay), k.margin].forEach(function (v, j) { t.getCell(i + 1, j).getText().setText(String(v)); });
    });
    for (var r = 0; r <= combos.length; r++) for (var j = 0; j < 4; j++) {
      var cell = t.getCell(r, j);
      cell.getFill().setSolidFill(r === 0 ? '#f3efeb' : '#ffffff');
      cell.getText().getTextStyle().setFontFamily(DECK_FONT).setFontSize(r === 0 ? 10 : 11)
        .setForegroundColor(r === 0 ? '#888888' : (j === 3 ? '#1e7a46' : '#2b2522')).setBold(j === 3 && r > 0);
      if (j > 0) cell.getText().getParagraphStyle().setParagraphAlignment(SlidesApp.ParagraphAlignment.END);
    }
  }
  var wm = parseFloat(String(c.proposal.worstMargin).replace('%', '')) || 0, barW = 360, y = 250;
  webDeckText_(s, '最慘疊加', 40, y, 80, 20, 11, '#2b2522');
  webDeckBox_(s, 130, y + 4, Math.max(6, barW * Math.min(wm, 100) / 100), 12, L.color);
  webDeckText_(s, c.proposal.worstMargin || '—', 140 + barW * Math.min(wm, 100) / 100, y, 80, 20, 11, L.color, true);
  y += 26;
  webDeckText_(s, '黃燈門檻', 40, y, 80, 20, 11, '#2b2522');
  webDeckBox_(s, 130, y + 4, barW * 0.3, 12, '#c9a227');
  webDeckText_(s, '30%', 140 + barW * 0.3, y, 60, 20, 11, '#a07800');
  if (c.proposal.worstCase) webDeckText_(s, '最慘情境：' + c.proposal.worstCase, 40, y + 30, DECK_W - 80, 36, 10, '#8a817a');
  webDeckFoot_(s, '逐字稿 5:06 最慘毛利｜2:57 疊加', 3);
}

function webDeckPlan_(s, c, all) {
  var month = c.startMonth, mm = Number(String(month).slice(5)) || 12;
  var list = all.filter(function (x) { return x.startMonth === month && x.period; });
  var overlap = list.some(function (x) { return x.id !== c.id && x.review.status === '審核通過' && webDeckOverlap_(x, c); });
  webDeckTitle_(s, mm + ' 月時程' + (overlap ? '：與已核准活動重疊' : '：不重疊'));
  // 一檔一列：左邊名稱與期間，右邊 1 日～月底的時間軸色條
  var lx = 40, tx0 = 300, tx1 = DECK_W - 40, days = 31, y = 76;
  [[1, mm + '/1'], [15, mm + '/15'], [31, mm + '/31']].forEach(function (d0) {
    webDeckText_(s, d0[1], tx0 + (tx1 - tx0) * (d0[0] - 1) / (days - 1) - 12, y - 4, 50, 14, 8, '#999999');
  });
  var day = function (t) { var m = String(t).match(/\/(\d+)/); return m ? Number(m[1]) : 1; };
  list.sort(function (a, b) { return day(a.period.split('–')[0]) - day(b.period.split('–')[0]); });
  var rows = list.slice(0, 7);
  rows.forEach(function (x, k) {
    var p = x.period.split('–'), a = day(p[0]), b = day(p[1] || p[0]), me = x.id === c.id, ry = y + 14 + k * 24;
    if (me) webDeckBox_(s, lx - 6, ry - 2, tx1 - lx + 12, 22, '#eef0f6');
    webDeckText_(s, (me ? '▶ 本案　' : '') + x.name + '　' + x.period + (me ? '' : '｜' + x.review.status),
      lx, ry + 1, tx0 - lx - 12, 18, 9.5, me ? '#0B132B' : '#5b524c', me);
    var bx = tx0 + (tx1 - tx0) * (a - 1) / (days - 1), bw = Math.max(8, (tx1 - tx0) * (b - a + 1) / (days - 1));
    if (bx + bw > tx1) bw = tx1 - bx;
    webDeckBox_(s, bx, ry + 4, bw, 12, me ? '#0B132B' : '#b9b0aa');
  });
  var y2 = y + 22 + rows.length * 24 + 6;
  var media = ['方圖', '直圖'].concat(/短影音/.test(String(c.platforms || '')) ? ['短影音'] : []).join('、');
  var col = String(c.proposal.color || '').split(/；|;/)[0];
  webDeckBox_(s, 40, y2, DECK_W - 80, col ? 54 : 32, '#faf8f6');
  webDeckText_(s, '素材：' + media + '（核准後系統自動產出）' + (col ? '\n主視覺：' + col : ''), 52, y2 + 8, DECK_W - 104, 44, 11, '#2b2522');
  webDeckText_(s, '看完請回 LINE 按：核准／要修改／退回', 40, y2 + (col ? 62 : 40), DECK_W - 80, 20, 11, '#8a817a');
  webDeckFoot_(s, '逐字稿 2:22 審核｜3:12 未核准不產素材', 4);
}

function webDeckMoney_(v) {
  var n = Number(String(v).replace(/[^\d.]/g, ''));
  return isNaN(n) || String(v) === '' ? String(v) : '$' + n.toLocaleString('en-US');
}

function webDeckOverlap_(a, b) {
  var pa = String(a.period).split('–'), pb = String(b.period).split('–');
  var n = function (t) { var m = String(t).match(/(\d+)\/(\d+)/); return m ? Number(m[1]) * 100 + Number(m[2]) : 0; };
  return n(pa[0]) <= n(pb[1]) && n(pb[0]) <= n(pa[1]);
}

/* ---------------- 素材往返審核（企業回饋：素材往返重工、LINE 難追） ----------------
 * 每張素材（方圖、直圖、短影音）一個審核頁：…/exec?id=D261203&review=方圖
 * - 版本：每次素材內容變了（系統產出、設計上傳、還原、腳本重產）就存一份到雲端硬碟，編成 V1、V2…
 * - 意見：可標在圖上（x、y 百分比）或影片秒數；狀態 待修改 → 已修改（設計上傳新版時勾選）→ 已確認（提意見的人）
 * - LINE 只提醒＋附審核頁連結（n8n「lumi 素材審核通知」）
 * 紀錄在試算表「素材審核紀錄」分頁，一列一個事件，不改其他分頁。
 */
var REVIEW_TAB = '素材審核紀錄';
var REVIEW_HEAD = ['時間', '類型', '活動編號', '核准版本', '素材', '版次', '意見ID', '角色', '帳號', '內容',
  '標記X', '標記Y', '秒數', '狀態', '檔案ID', '雜湊', '回應意見'];
var REVIEW_FOLDER = 'lumi 素材版本（審核用）';
var REVIEW_KINDS = ['方圖', '直圖', '短影音'];

function webReviewSheet_() {
  var ss = SpreadsheetApp.getActive();
  var sh = ss.getSheetByName(REVIEW_TAB);
  if (!sh) {
    sh = ss.insertSheet(REVIEW_TAB);
    sh.getRange(1, 1, 1, REVIEW_HEAD.length).setValues([REVIEW_HEAD]).setFontWeight('bold');
    sh.setFrozenRows(1);
  }
  return sh;
}

function webReviewRows_(id, ver, kind) {
  var sh = webReviewSheet_();
  var n = sh.getLastRow();
  if (n < 2) return [];
  var v = sh.getRange(2, 1, n - 1, REVIEW_HEAD.length).getDisplayValues();
  return v.map(function (r) {
    var o = {}; REVIEW_HEAD.forEach(function (h, i) { o[h] = r[i]; }); return o;
  }).filter(function (o) {
    return (!id || o['活動編號'] === id) && (!ver || o['核准版本'] === ver) && (!kind || o['素材'] === kind);
  });
}

function webReviewAppend_(o) {
  o['時間'] = o['時間'] || Utilities.formatDate(new Date(), 'Asia/Taipei', 'yyyy-MM-dd HH:mm:ss');
  webReviewSheet_().appendRow(REVIEW_HEAD.map(function (h) { return o[h] === undefined ? '' : o[h]; }));
}

/** 誰在操作：預覽模式沒有登入 → 用網頁上「我是」選的角色；正式上線依帳號 */
function webReviewWho_(role) {
  var real = webRole_();
  var r = webPreview_() && ['主管', '行銷', '設計'].indexOf(role) >= 0 ? role : real;
  var email = '';
  try { email = Session.getActiveUser().getEmail() || ''; } catch (e) {}
  return { role: r, email: email };
}

function webReviewCheck_(id, kind) {
  if (!/^D\d{6}$/.test(String(id || ''))) throw new Error('活動編號格式不對');
  if (REVIEW_KINDS.indexOf(kind) < 0) throw new Error('素材種類不對');
}

function webReviewCampaign_(id) {
  var d = webGetData(false, false);
  var c = (d.campaigns || []).filter(function (x) { return x.id === id; })[0];
  if (!c) throw new Error('找不到 ' + id);
  if (!c.approved) throw new Error(id + ' 還沒核准，沒有素材可以審核');
  return c;
}

function webReviewSource_(c, kind) {
  return kind === '方圖' ? c.creative.square : kind === '直圖' ? c.creative.story : c.creative.video;
}

/** 素材內容變了就存一版（雲端硬碟，知道連結的人可看，跟 GitHub 公開素材同等級） */
function webReviewSnapshot_(c, kind, who, note, responds) {
  var src = webReviewSource_(c, kind);
  if (!src) return null;
  var ver = c.review.approvedVersion || 'v1';
  var res = UrlFetchApp.fetch(src, { muteHttpExceptions: true });
  if (res.getResponseCode() !== 200) return null;
  var blob = res.getBlob();
  var hash = Utilities.computeDigest(Utilities.DigestAlgorithm.MD5, blob.getBytes())
    .map(function (b) { return ('0' + (b & 255).toString(16)).slice(-2); }).join('');
  var versions = webReviewRows_(c.id, ver, kind).filter(function (o) { return o['類型'] === '版本'; });
  var last = versions[versions.length - 1];
  if (last && last['雜湊'] === hash) return null;
  var rev = 'V' + (versions.length + 1);
  var folders = DriveApp.getFoldersByName(REVIEW_FOLDER);
  var folder = folders.hasNext() ? folders.next() : DriveApp.createFolder(REVIEW_FOLDER);
  var ext = kind === '短影音' ? '.mp4' : '.png';
  var file = folder.createFile(blob.setName(c.id + '_' + ver + '_' + kind + '_' + rev + ext));
  file.setSharing(DriveApp.Access.ANYONE_WITH_LINK, DriveApp.Permission.VIEW);
  webReviewAppend_({ '類型': '版本', '活動編號': c.id, '核准版本': ver, '素材': kind, '版次': rev,
    '角色': who ? who.role : '系統', '帳號': who ? who.email : '', '內容': note || (versions.length ? '素材已更新' : '核准後系統產出'),
    '檔案ID': file.getId(), '雜湊': hash, '回應意見': (responds || []).join(',') });
  return rev;
}

function webReviewUrl_(id, kind) {
  return ScriptApp.getService().getUrl() + '?id=' + id + '&review=' + encodeURIComponent(kind);
}

function webReviewNotify_(to, text, id, kind) {
  to = (to || []).filter(function (r, i, a) { return r && a.indexOf(r) === i; });
  if (!to.length) return { ok: true };
  return webCallN8n_('lumi-review-notice', { source: 'apps-script', to: to,
    text: text + '\n👉 打開審核頁：' + webReviewUrl_(id, kind) });
}

/** 審核頁要的資料；順便檢查素材有沒有變（變了就自動存新版） */
function webReview(id, kind) {
  requireWebRole_(['主管', '行銷', '設計']);
  webReviewCheck_(id, kind);
  var c = webReviewCampaign_(id);
  var ver = c.review.approvedVersion || 'v1';
  var lock = LockService.getDocumentLock();
  if (lock.tryLock(15000)) {
    try { webReviewSnapshot_(c, kind, null, '', []); } catch (e) { console.warn('素材存版失敗：' + e); }
    finally { lock.releaseLock(); }
  }
  var rows = webReviewRows_(id, ver, kind);
  var versions = rows.filter(function (o) { return o['類型'] === '版本'; }).map(function (o) {
    var fid = o['檔案ID'];
    return { rev: o['版次'], role: o['角色'], email: o['帳號'], time: o['時間'], note: o['內容'],
      responds: o['回應意見'] ? o['回應意見'].split(',') : [],
      img: kind === '短影音' ? '' : 'https://lh3.googleusercontent.com/d/' + fid,
      play: kind === '短影音' ? 'https://drive.google.com/file/d/' + fid + '/preview' : '',
      download: 'https://drive.google.com/uc?export=download&id=' + fid };
  });
  var comments = {}, order = [];
  rows.forEach(function (o) {
    var cid = o['意見ID'];
    if (o['類型'] === '意見') {
      comments[cid] = { cid: cid, no: order.length + 1, rev: o['版次'], role: o['角色'], email: o['帳號'], time: o['時間'],
        text: o['內容'], x: o['標記X'], y: o['標記Y'], sec: o['秒數'], status: '待修改', replies: [], fixedIn: '' };
      order.push(cid);
    } else if (comments[cid] && o['類型'] === '回覆') {
      comments[cid].replies.push({ role: o['角色'], time: o['時間'], text: o['內容'] });
    } else if (comments[cid] && o['類型'] === '狀態') {
      comments[cid].status = o['狀態'];
      if (o['狀態'] === '已修改') comments[cid].fixedIn = o['版次'];
      if (o['內容']) comments[cid].replies.push({ role: o['角色'], time: o['時間'], text: o['內容'] });
    }
  });
  return {
    id: id, name: c.name, ver: ver, kind: kind, period: c.period,
    current: versions.length ? versions[versions.length - 1].rev : '',
    live: webReviewSource_(c, kind),
    versions: versions,
    comments: order.map(function (k) { return comments[k]; }),
    canUpload: kind !== '短影音',
    me: webRole_(), preview: !!webPreview_()
  };
}

function webReviewComment(id, kind, rev, text, x, y, sec, role) {
  requireWebRole_(['主管', '行銷', '設計']);
  webReviewCheck_(id, kind);
  text = String(text || '').trim();
  if (!text) throw new Error('請先寫意見');
  if (text.length > 500) throw new Error('意見請在 500 字以內');
  var c = webReviewCampaign_(id), who = webReviewWho_(role);
  var cid = 'C' + new Date().getTime().toString(36);
  var num = function (v, max) { var n = Number(v); return v === '' || v === null || isNaN(n) ? '' : Math.max(0, Math.min(max, Math.round(n * 10) / 10)); };
  webReviewAppend_({ '類型': '意見', '活動編號': id, '核准版本': c.review.approvedVersion || 'v1', '素材': kind,
    '版次': String(rev || ''), '意見ID': cid, '角色': who.role, '帳號': who.email, '內容': text,
    '標記X': num(x, 100), '標記Y': num(y, 100), '秒數': num(sec, 600), '狀態': '待修改' });
  var to = who.role === '設計' ? ['行銷'] : ['設計'];
  var line = webReviewNotify_(to, '🖍 ' + id + ' ' + c.name + '｜' + kind + ' 有新意見（' + who.role + '）\n「' + text.slice(0, 60) + '」', id, kind);
  var out = webReview(id, kind); out.notice = line; return out;
}

function webReviewReply(id, kind, cid, text, role) {
  requireWebRole_(['主管', '行銷', '設計']);
  webReviewCheck_(id, kind);
  text = String(text || '').trim();
  if (!text) throw new Error('請先寫回覆');
  var c = webReviewCampaign_(id), who = webReviewWho_(role);
  var base = webReviewRows_(id, c.review.approvedVersion || 'v1', kind).filter(function (o) { return o['類型'] === '意見' && o['意見ID'] === cid; })[0];
  if (!base) throw new Error('找不到這則意見');
  webReviewAppend_({ '類型': '回覆', '活動編號': id, '核准版本': c.review.approvedVersion || 'v1', '素材': kind,
    '意見ID': cid, '角色': who.role, '帳號': who.email, '內容': text.slice(0, 500) });
  var to = who.role === base['角色'] ? ['設計'] : [base['角色']];
  var line = webReviewNotify_(to, '💬 ' + id + '｜' + kind + ' 意見有新回覆（' + who.role + '）\n「' + text.slice(0, 60) + '」', id, kind);
  var out = webReview(id, kind); out.notice = line; return out;
}

/** 提意見的人確認（已確認）或退回再改（待修改） */
function webReviewStatus(id, kind, cid, status, role) {
  requireWebRole_(['主管', '行銷', '設計']);
  webReviewCheck_(id, kind);
  if (['已確認', '待修改'].indexOf(status) < 0) throw new Error('狀態不對');
  var c = webReviewCampaign_(id), who = webReviewWho_(role), ver = c.review.approvedVersion || 'v1';
  var rows = webReviewRows_(id, ver, kind);
  if (!rows.some(function (o) { return o['類型'] === '意見' && o['意見ID'] === cid; })) throw new Error('找不到這則意見');
  webReviewAppend_({ '類型': '狀態', '活動編號': id, '核准版本': ver, '素材': kind, '意見ID': cid,
    '角色': who.role, '帳號': who.email, '狀態': status });
  var data = webReview(id, kind);
  var left = data.comments.filter(function (x) { return x.status !== '已確認'; }).length;
  var no = (data.comments.filter(function (x) { return x.cid === cid; })[0] || {}).no || '';
  data.notice = webReviewNotify_(['設計'], (status === '已確認' ? '✅ ' : '↩ ') + id + '｜' + kind + ' 意見 ' + no + ' ' +
    (status === '已確認' ? '已確認' : '要再修改') + '（' + who.role + '），還有 ' + left + ' 則未確認', id, kind);
  return data;
}

/** 設計在審核頁上傳（或還原）後：存新版、把勾選的意見改成已修改、通知提意見的人 */
function webReviewUploaded(id, kind, responds, note, role) {
  requireWebRole_(['設計']);
  webReviewCheck_(id, kind);
  var c = webReviewCampaign_(id), who = webReviewWho_(role), ver = c.review.approvedVersion || 'v1';
  responds = (responds || []).map(String).filter(function (x) { return /^C[0-9a-z]+$/.test(x); });
  var rev = webReviewSnapshot_(c, kind, who, String(note || '').slice(0, 200) || '設計上傳修改版', responds);
  var rows = webReviewRows_(id, ver, kind);
  var authors = [];
  responds.forEach(function (cid) {
    var base = rows.filter(function (o) { return o['類型'] === '意見' && o['意見ID'] === cid; })[0];
    if (!base) return;
    authors.push(base['角色']);
    webReviewAppend_({ '類型': '狀態', '活動編號': id, '核准版本': ver, '素材': kind, '意見ID': cid, '版次': rev || '',
      '角色': who.role, '帳號': who.email, '狀態': '已修改', '內容': note ? String(note).slice(0, 200) : '' });
  });
  var data = webReview(id, kind);
  var nos = data.comments.filter(function (x) { return responds.indexOf(x.cid) >= 0; }).map(function (x) { return x.no; });
  data.notice = webReviewNotify_(authors.length ? authors : ['行銷'], '🎨 設計已上傳 ' + id + ' ' + c.name + '｜' + kind + ' ' + (data.current || '') +
    (nos.length ? '\n回應意見 ' + nos.join('、') + '，請確認' : '\n請確認新版'), id, kind);
  return data;
}

/** 活動卡用：每檔每種素材還沒確認的意見數 */
function webReviewOpenCounts_() {
  var out = {};
  try {
    var rows = webReviewRows_('', '', '');
    var st = {};
    rows.forEach(function (o) {
      var k = o['活動編號'] + '|' + o['核准版本'] + '|' + o['素材'];
      if (o['類型'] === '意見') st[k + '|' + o['意見ID']] = '待修改';
      if (o['類型'] === '狀態' && st[k + '|' + o['意見ID']] !== undefined) st[k + '|' + o['意見ID']] = o['狀態'];
    });
    Object.keys(st).forEach(function (k) {
      if (st[k] === '已確認') return;
      var p = k.split('|'), id = p[0], ver = p[1], kind = p[2];
      out[id] = out[id] || { ver: ver };
      if (out[id].ver !== ver) return;
      out[id][kind] = (out[id][kind] || 0) + 1;
    });
  } catch (e) { console.warn(e); }
  return out;
}
