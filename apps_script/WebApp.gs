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

function doGet() {
  return HtmlService.createTemplateFromFile('Index').evaluate()
    .setTitle('電商活動提案與投放自動化｜lumi')
    .addMetaTag('viewport', 'width=device-width, initial-scale=1')
    .setXFrameOptionsMode(HtmlService.XFrameOptionsMode.ALLOWALL);
}

/**
 * 網頁呼叫：讀「儀表板」分頁（值、顏色、粗體、合併儲存格、欄寬、圖表）。
 * refresh＝true 時先執行「程式碼.gs」的 refresh_()，等同在試算表勾「立即更新」。
 */
function webGetDashboard(refresh) {
  if (refresh && typeof refresh_ === 'function') refresh_();
  var sh = SpreadsheetApp.getActive().getSheetByName(WEB_DASH);
  if (!sh) throw new Error('找不到「' + WEB_DASH + '」分頁');
  var nr = sh.getLastRow();
  var full = sh.getRange(1, 1, nr, sh.getLastColumn()).getDisplayValues();
  // 只取有內容的欄，避免讀到圖表佔用的大量空白欄
  var nc = 1;
  full.forEach(function (row) { for (var c = row.length - 1; c >= nc; c--) if (row[c] !== '') { nc = c + 1; break; } });
  var rg = sh.getRange(1, 1, nr, nc);
  var out = {
    values: full.map(function (row) { return row.slice(0, nc); }),
    cols: [], hiddenRows: [], merges: [], charts: [],
    loaded: Utilities.formatDate(new Date(), 'Asia/Taipei', 'yyyy-MM-dd HH:mm:ss')
  };
  var safe = function (name, fn, fallback) {
    try { out[name] = fn(); } catch (e) { out[name] = fallback; console.warn(name + '：' + e.message); }
  };
  var blank = function (v) { return out.values.map(function (row) { return row.map(function () { return v; }); }); };
  safe('bg', function () { return rg.getBackgrounds(); }, blank('#ffffff'));
  safe('color', function () { return rg.getFontColors(); }, blank('#000000'));
  safe('weight', function () { return rg.getFontWeights(); }, blank('normal'));
  safe('size', function () { return rg.getFontSizes(); }, blank(10));
  safe('align', function () { return rg.getHorizontalAlignments(); }, blank('general-left'));
  safe('wrap', function () { return rg.getWraps(); }, blank(false));
  safe('links', function () { return blank(''); }, blank(''));
  safe('merges', function () {
    return rg.getMergedRanges().map(function (m) { return [m.getRow(), m.getColumn(), m.getNumRows(), m.getNumColumns()]; });
  }, []);
  safe('cols', function () {
    var w = []; for (var c = 1; c <= nc; c++) w.push(sh.isColumnHiddenByUser(c) ? 0 : sh.getColumnWidth(c)); return w;
  }, out.values[0].map(function () { return 120; }));
  safe('hiddenRows', function () {
    var h = []; for (var r = 1; r <= nr; r++) h.push(sh.isRowHiddenByUser(r)); return h;
  }, out.values.map(function () { return false; }));
  safe('charts', function () {
    var list = [];
    sh.getCharts().forEach(function (ch) {
      try {
        var ci = ch.getContainerInfo();
        list.push({ row: ci.getAnchorRow(), col: ci.getAnchorColumn(),
          img: 'data:image/png;base64,' + Utilities.base64Encode(ch.getAs('image/png').getBytes()) });
      } catch (e) { console.warn('圖表：' + e.message); }
    });
    return list;
  }, []);
  return out;
}

/** 網頁呼叫：每檔活動的細節（點開活動時用） */
function webGetData(noCache) {
  var ss = SpreadsheetApp.getActive();
  var today = webToday_(ss);
  var master = webReadMaster_(ss);
  var month = webMonth_(master);
  var gh = webGithub_(month, noCache);
  var week = webReadWeek_(ss);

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
                   worst: p['組合' + n + '_最慘疊加毛利率'] || '' };
        }).filter(function (c) { return c.name; }),
        worstMargin: r['試算最低毛利'] || p['最慘毛利率'] || '',
        light: p['毛利燈號'] || '', check: p['系統檢核'] || ''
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
        square: files['方圖'] || '', story: files['直圖'] || '',
        needVideo: needVideo, video: files['短影音_有聲'] || files['短影音'] || '',
        script: script, copy: gh.copy[id] || []
      },
      // ⑤ 上線與成效（R27–R29）
      live: live, liveText: liveText,
      perf: hasPerf ? {
        range: r.__d['成效區間'] || '', spend: r['廣告花費（NT$）'], purchases: r['購買數'],
        revenue: r['購買金額（NT$）'], cpa: r['CPA（NT$）'], roas: r['ROAS']
      } : null
    };
  });

  return {
    updated: Utilities.formatDate(new Date(), 'Asia/Taipei', 'yyyy-MM-dd HH:mm'),
    today: Utilities.formatDate(today, 'Asia/Taipei', 'yyyy-MM-dd'),
    month: month, repo: 'https://github.com/' + WEB_REPO,
    ghError: gh.error || '',
    campaigns: campaigns,
    week: week
  };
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
  var res = { title: '', overall: [], actions: [] };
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
    if (a === '【素材明細】') {
      var head = v[i + 1].map(function (c) { return String(c).trim(); });
      var ci = function (n) { return head.indexOf(n); };
      for (var k = i + 2; k < v.length && String(v[k][0]).trim() && String(v[k][0]).indexOf('【') !== 0; k++) {
        var act = v[k][ci('建議')];
        if (/加碼|暫停|需觀察/.test(act)) {
          res.actions.push({ platform: v[k][ci('平台')], ad: v[k][ci('素材')], action: act, why: v[k][ci('數據依據與條件')] });
        }
      }
    }
  }
  return res;
}

function webMonth_(master) {
  for (var i = 0; i < master.length; i++) {
    var d = webDate_(master[i]['開始日']);
    if (d) return Utilities.formatDate(d, 'Asia/Taipei', 'yyyy-MM');
  }
  return Utilities.formatDate(new Date(), 'Asia/Taipei', 'yyyy-MM');
}

/* ---------------- GitHub（系統產出） ---------------- */

function webGithub_(month, noCache) {
  var cache = CacheService.getScriptCache();
  var key = 'web_gh_' + month;
  if (!noCache) {
    var hit = cache.get(key);
    if (hit) return JSON.parse(hit);
  }
  var res = { proposals: {}, files: {}, scripts: {}, copy: {}, error: '' };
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
      [['方圖', ['png', 'jpg']], ['直圖', ['png', 'jpg']], ['短影音_有聲', ['mp4']], ['短影音', ['mp4']]].forEach(function (k) {
        for (var i = 0; i < k[1].length; i++) {
          var url = raw + encodeURI(dir + '成品/' + id + '_' + k[0] + '.' + k[1][i]);
          if (webExists_(url)) { found[k[0]] = url; break; }
        }
      });
      if (Object.keys(found).length) res.files[id] = found;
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
  return res;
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
