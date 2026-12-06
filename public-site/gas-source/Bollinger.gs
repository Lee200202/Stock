/* ==================================================================
   布林通道形態（v244，管理者 2026/12/06 定案，規格見 docs/布林通道形態/規格.md）

   兩處共用同一段計算：
     1. 這個檔案：AI 對話的「布林形態」查詢、以及個股警示底稿附帶的收盤序列。
     2. JavaScript.html：訪客開了「布林形態」後，在前端用自己的參數即時算。
   BB-CORE-BEGIN 到 BB-CORE-END 之間兩邊必須一字不差，
   scripts/check_bollinger_core.cjs 會比對並跑判定案例；要改就兩邊一起改。

   價格口徑：與網站 K 線圖預設一致（日K快取，減資與面額變更已還原、未還原除權息）。
   ================================================================== */

/* BB-CORE-BEGIN */
var BB_META = {
  open_up: { name: '開口向上', plain: '擴張轉多', tone: 'bull' },
  open_down: { name: '開口向下', plain: '擴張轉空', tone: 'bear' },
  squeeze: { name: '持續收口', plain: '收斂整理', tone: 'flat' },
  all_up: { name: '三線齊上', plain: '上升通道', tone: 'bull' },
  all_down: { name: '三線齊跌', plain: '下降通道', tone: 'bear' },
  all_flat: { name: '三線走平', plain: '橫向區間', tone: 'flat' }
};
var BB_ORDER = ['all_up', 'all_flat', 'all_down', 'open_up', 'squeeze', 'open_down'];
var BB_DEF = { period: 20, mult: 2, lookback: 5, slopePct: 0.5, expandPct: 20, shrinkPct: 10 };
var BB_DISCLAIMER = '依影片口訣整理，僅供觀察，不構成投資建議。';
/* v2.2 口訣細化（管理者 2026/12/06，只改動作文字、不改形態）：本站 2017–2026 逐日資料三段期間都成立的兩項。
   三線齊上碰上軌且中軌斜率 > 1.5%、帶寬不縮 → 分批減倉留底倉；開口向下且帶寬 ≥ 30%、%B ≤ 0.05 → 急殺末端超賣提醒。 */
var BB_REFINE = { rideSlope: 0.015, rideBwRatio: 1.0, crashBw: 0.30, crashPctB: 0.05 };

/** bars：由舊到新 [{close, high, low}]；只有最後一根會用到高低。回傳與 bars 等長，算不出的位置是 null。 */
function bbSeries_(bars, period, mult) {
  var out = [], i, j;
  for (i = 0; i < bars.length; i++) {
    if (i < period - 1) { out.push(null); continue; }
    var sum = 0;
    for (j = i - period + 1; j <= i; j++) { sum += bars[j].close; }
    var mid = sum / period, sq = 0;
    for (j = i - period + 1; j <= i; j++) { sq += (bars[j].close - mid) * (bars[j].close - mid); }
    var sd = Math.sqrt(sq / period), up = mid + mult * sd, low = mid - mult * sd;
    out.push({ mid: mid, upper: up, lower: low, bw: mid > 0 ? (up - low) / mid : 0 });
  }
  return out;
}

function bbOpts_(o) {
  var r = {}, k;
  for (k in BB_DEF) { if (BB_DEF.hasOwnProperty(k)) { r[k] = o && isFinite(Number(o[k])) && Number(o[k]) > 0 ? Number(o[k]) : BB_DEF[k]; } }
  r.period = Math.round(r.period); r.lookback = Math.round(r.lookback);
  return r;
}

/** 收盤在通道裡的相對位置（%B）。 */
function bbPos_(pctB) {
  if (pctB > 1) { return { key: 'above', label: '上軌之上' }; }
  if (pctB >= 0.8) { return { key: 'nearUp', label: '近上軌' }; }
  if (pctB >= 0.4 && pctB <= 0.6) { return { key: 'nearMid', label: '近中軌' }; }
  if (pctB >= 0 && pctB <= 0.2) { return { key: 'nearLow', label: '近下軌' }; }
  if (pctB < 0) { return { key: 'below', label: '下軌之下' }; }
  return { key: 'between', label: '軌道之間' };
}

/** 形態 × 位置 → 口訣動作。m（可省略）：{ sm 中軌斜率, bwRatio 帶寬比, bw 帶寬 }，給兩項細化用。 */
function bbAction_(key, pctB, m) {
  m = m || {};
  if (key === 'all_up') {
    if (pctB >= 0.4 && pctB <= 0.6) { return '中軌建倉：回到中軌附近可分批布局'; }
    if (pctB >= 0.8) {
      if (m.sm > BB_REFINE.rideSlope && m.bwRatio >= BB_REFINE.rideBwRatio) { return '上軌分批減倉（強勢沿軌，留底倉設移動停利）'; }
      return '上軌減倉：分批獲利了結';
    }
    return '持股，等回到中軌或碰到上軌再動作';
  }
  if (key === 'all_flat') {
    if (pctB <= 0.2) { return '下軌低吸'; }
    if (pctB >= 0.8) { return '上軌高拋'; }
    return '區間中段，等靠近上軌或下軌';
  }
  if (key === 'all_down') {
    if (pctB <= 0.2) { return '下軌博弈：只用小部位搶反彈'; }
    if (pctB >= 0.4) { return '中軌止盈：反彈到中軌附近先出場'; }
    return '下跌趨勢，不追';
  }
  if (key === 'open_up') { return '多頭啟動訊號，順勢跟進'; }
  if (key === 'squeeze') { return '方向未明，觀望，等突破方向確定'; }
  if (key === 'open_down') {
    if (m.bw >= BB_REFINE.crashBw && pctB <= BB_REFINE.crashPctB) { return '急殺末端超賣，提防反抽（勿追空）'; }
    return '空頭訊號，離場保本';
  }
  return '';
}

function bbPct_(x) { return (x >= 0 ? '+' : '') + (Math.round(x * 10000) / 100).toFixed(2) + '%'; }

/* 某一天（index i）的形態，用於今天與「近 5 日是否出現過持續收口」。 */
function bbShapeAt_(s, i, o) {
  var cur = s[i], prev = s[i - o.lookback];
  if (!cur || !prev || !(cur.mid > 0)) { return null; }
  var thr = o.slopePct / 100;
  var su = (cur.upper - prev.upper) / cur.mid, sm = (cur.mid - prev.mid) / cur.mid, sl = (cur.lower - prev.lower) / cur.mid;
  var shrinking = true, k;
  for (k = i - o.lookback + 1; k <= i; k++) { if (!s[k - 1] || !(s[k].bw < s[k - 1].bw)) { shrinking = false; break; } }
  var expand = cur.bw >= prev.bw * (1 + o.expandPct / 100), shrink = cur.bw <= prev.bw * (1 - o.shrinkPct / 100);
  var key = null;
  if (expand && su > thr && sl < -thr) { key = 'open'; }
  else if (shrink && shrinking) { key = 'squeeze'; }
  else if (sm > thr && su >= -thr && sl >= -thr) { key = 'all_up'; }
  else if (sm < -thr && su <= thr && sl <= thr) { key = 'all_down'; }
  else if (Math.abs(su) <= thr && Math.abs(sm) <= thr && Math.abs(sl) <= thr) { key = 'all_flat'; }
  return { key: key, su: su, sm: sm, sl: sl, thr: thr, expand: expand, shrink: shrink, shrinking: shrinking,
    bwChg: prev.bw > 0 ? cur.bw / prev.bw - 1 : 0 };
}

/* 六種都不符合時：每一種差了哪些條件，取差最少的那一種（同分照判定順序）。給 AI 說明「最接近」用。 */
function bbNearest_(t) {
  var thr = t.thr, p = bbPct_(thr), q = '-' + p.slice(1), list = [
    ['open', [[t.expand, '帶寬沒有比 5 日前擴大到門檻（目前 ' + bbPct_(t.bwChg) + '）'], [t.su > thr, '上軌斜率 ' + bbPct_(t.su) + ' 未大於 ' + p], [t.sl < -thr, '下軌斜率 ' + bbPct_(t.sl) + ' 未小於 ' + q]]],
    ['squeeze', [[t.shrink, '帶寬沒有比 5 日前縮小到門檻（目前 ' + bbPct_(t.bwChg) + '）'], [t.shrinking, '近 5 日帶寬並非每天都比前一天窄']]],
    ['all_up', [[t.sm > thr, '中軌斜率 ' + bbPct_(t.sm) + ' 未大於 ' + p], [t.su >= -thr, '上軌斜率 ' + bbPct_(t.su) + ' 低於 ' + q], [t.sl >= -thr, '下軌斜率 ' + bbPct_(t.sl) + ' 低於 ' + q]]],
    ['all_down', [[t.sm < -thr, '中軌斜率 ' + bbPct_(t.sm) + ' 未小於 ' + q], [t.su <= thr, '上軌斜率 ' + bbPct_(t.su) + ' 高於 ' + p], [t.sl <= thr, '下軌斜率 ' + bbPct_(t.sl) + ' 高於 ' + p]]],
    ['all_flat', [[Math.abs(t.su) <= thr, '上軌斜率 ' + bbPct_(t.su) + ' 超出 ±' + p.slice(1)], [Math.abs(t.sm) <= thr, '中軌斜率 ' + bbPct_(t.sm) + ' 超出 ±' + p.slice(1)], [Math.abs(t.sl) <= thr, '下軌斜率 ' + bbPct_(t.sl) + ' 超出 ±' + p.slice(1)]]]
  ], best = null;
  list.forEach(function (row) {
    var miss = row[1].filter(function (c) { return !c[0]; }).map(function (c) { return c[1]; });
    if (!best || miss.length < best.miss.length) { best = { key: row[0], miss: miss }; }
  });
  var name = best.key === 'open' ? '開口向上／開口向下' : BB_META[best.key].name;
  return { name: name, miss: best.miss };
}

/**
 * 最後一根的布林形態與口訣：斜率、寬度優先、齊上齊跌看中軌、位置、口訣動作、觸及時機。
 * bars 由舊到新；opts 見 BB_DEF。回傳 status：matched／none／insufficient。
 */
function bbEvaluate_(bars, opts) {
  var o = bbOpts_(opts);
  bars = (bars || []).filter(function (b) { return b && b.close > 0; });
  if (bars.length < o.period + o.lookback) {
    return { status: 'insufficient', key: null, need: o.period + o.lookback, have: bars.length, opts: o, disclaimer: BB_DISCLAIMER };
  }
  var s = bbSeries_(bars, o.period, o.mult), i = s.length - 1, cur = s[i], last = bars[i];
  var t = bbShapeAt_(s, i, o);
  if (!t) { return { status: 'insufficient', key: null, need: o.period + o.lookback, have: bars.length, opts: o, disclaimer: BB_DISCLAIMER }; }
  var key = t.key === 'open' ? (last.close >= cur.mid ? 'open_up' : 'open_down') : t.key;
  var span = cur.upper - cur.lower, pctB = span > 0 ? (last.close - cur.lower) / span : 0.5, pos = bbPos_(pctB);
  var hi = last.high > 0 ? last.high : last.close, lo = last.low > 0 ? last.low : last.close;
  var timing = [];
  if (key === 'all_up' && lo <= cur.mid * 1.005 && last.close >= cur.mid) { timing.push({ kind: 'mid_buy', text: '今日最低觸及中軌、收在中軌之上，符合中軌建倉時機' }); }
  if ((key === 'all_up' || key === 'all_flat') && hi >= cur.upper * 0.995) {
    timing.push({ kind: key === 'all_up' ? 'up_trim' : 'up_sell', text: key === 'all_up' ? '今日最高觸及上軌，符合上軌減倉時機' : '今日最高觸及上軌，符合上軌高拋時機' });
    if (last.close > cur.upper) { timing.push({ kind: 'ride', text: '收盤站上上軌，屬沿軌強勢，口訣為' + (key === 'all_up' ? '分批減倉' : '分批高拋') + '，不必一次出清' }); }
  }
  if ((key === 'all_flat' || key === 'all_down') && lo <= cur.lower * 1.005) {
    timing.push({ kind: key === 'all_flat' ? 'low_buy' : 'low_bet', text: key === 'all_flat' ? '今日最低觸及下軌，符合下軌低吸時機' : '今日最低觸及下軌，符合下軌博弈時機' });
  }
  if (key === 'all_down' && hi >= cur.mid * 0.995) { timing.push({ kind: 'mid_exit', text: '今日最高觸及中軌，符合中軌止盈時機' }); }
  /* 開口啟動日：收口剛結束（近 5 日出現過持續收口，或昨天帶寬在近 120 日最窄的 20%）＋收盤出軌＋帶寬比昨天寬。 */
  var y = s[i - 1], launch = '', squeezed = false, tight = false, k;
  for (k = i - 5; k <= i - 1; k++) { var a = k >= 0 ? bbShapeAt_(s, k, o) : null; if (a && a.key === 'squeeze') { squeezed = true; } }
  if (y && i - 120 >= 0 && s[i - 120]) {
    var w = [];
    for (k = i - 120; k <= i - 1; k++) { if (s[k]) { w.push(s[k].bw); } }
    w.sort(function (p, q) { return p - q; });
    tight = y.bw <= w[Math.floor(w.length * 0.2)];
  }
  if (y && (squeezed || tight) && cur.bw > y.bw) {
    if (last.close > cur.upper) { launch = 'up'; timing.push({ kind: 'launch', text: '收口後今日收盤突破上軌、帶寬轉寬，為開口啟動日' }); }
    else if (last.close < cur.lower) { launch = 'down'; timing.push({ kind: 'launch', text: '收口後今日收盤跌破下軌、帶寬轉寬，為開口啟動日' }); }
  }
  var meta = key ? BB_META[key] : null;
  return {
    status: key ? 'matched' : 'none', key: key, name: meta ? meta.name : '', plain: meta ? meta.plain : '', tone: meta ? meta.tone : '',
    action: key ? bbAction_(key, pctB, { sm: t.sm, bwRatio: 1 + t.bwChg, bw: cur.bw }) : '', pctB: pctB, pos: pos.label, posKey: pos.key, timing: timing, launch: launch,
    squeezeBefore: squeezed, tightBefore: tight,
    slopes: { upper: t.su, mid: t.sm, lower: t.sl }, bw: cur.bw, bwChg: t.bwChg,
    levels: { upper: cur.upper, mid: cur.mid, lower: cur.lower, close: last.close, high: hi, low: lo },
    nearest: key ? null : bbNearest_(t), opts: o, disclaimer: BB_DISCLAIMER
  };
}
/* BB-CORE-END */

/* ---------- 以下只在 Apps Script 用 ---------- */

/** 日K → 週K（週一為一週的開始，與 K 線圖 aggregate_ 同一套分組）。 */
function bbWeekKey_(date) {
  var p = String(date).slice(0, 10).split('/'), d = new Date(Number(p[0]), Number(p[1]) - 1, Number(p[2]));
  var day = d.getDay() === 0 ? 7 : d.getDay();
  d.setDate(d.getDate() - day + 1);
  return d.getFullYear() + '/' + ('0' + (d.getMonth() + 1)).slice(-2) + '/' + ('0' + d.getDate()).slice(-2);
}
function bbWeekly_(rows) {
  var out = [], last = null;
  rows.forEach(function (r) {
    var wk = bbWeekKey_(r.date);
    if (!last || last.wk !== wk) { last = { wk: wk, date: r.date, high: r.high, low: r.low, close: r.close }; out.push(last); }
    else { last.high = Math.max(last.high, r.high); last.low = Math.min(last.low, r.low); last.close = r.close; last.date = r.date; }
  });
  return out;
}
function bbRound_(x) { return Math.round(x * 100) / 100; }

/** 警示底稿附帶的序列：最近 180 根日收盤、180 根週收盤，以及最後一週的週一日期與週高低。 */
function bbBaseFields_(rows) {
  rows = (rows || []).filter(function (r) { return r && r.close > 0; });
  var wk = bbWeekly_(rows), lw = wk[wk.length - 1];
  if (!lw) { return null; }
  return { c: rows.slice(-180).map(function (r) { return bbRound_(r.close); }),
    w: wk.slice(-180).map(function (r) { return bbRound_(r.close); }), wk: lw.wk, wh: lw.high, wl: lw.low };
}

/* AI 查詢用：問句裡的週K與參數。沒講就用預設日K 20／2。 */
function bbQueryOpts_(q) {
  q = String(q || '');
  var o = { period: 20, mult: 2 }, m;
  if (/短線/.test(q)) { o = { period: 10, mult: 1.9 }; }
  if (/波段/.test(q)) { o = { period: 50, mult: 2.1 }; }
  m = q.match(/(\d{1,2})\s*(?:日|天|週|周|根)[^\d]{0,8}?(\d(?:\.\d+)?)\s*倍/);
  if (m && Number(m[1]) >= 5 && Number(m[1]) <= 60 && Number(m[2]) >= 1 && Number(m[2]) <= 4) { o = { period: Number(m[1]), mult: Number(m[2]) }; }
  o.week = /週\s*K|周\s*K|週線|周線|週布林|周布林/i.test(q);
  return o;
}

/** AI 查詢「布林形態」：後端把判定全部算好，模型只負責講。 */
function bollingerLookup_(stock, q) {
  var opts = bbQueryOpts_(q), k = [];
  try { k = getCachedDailyK(stock.code) || []; } catch (e) { k = []; }
  var day = Utilities.formatDate(new Date(), TZ, 'yyyy/MM/dd'), hm = Number(Utilities.formatDate(new Date(), TZ, 'HHmm'));
  k = k.filter(function (r) { return r && r.date && r.close > 0 && String(r.date).slice(0, 10) <= day; })
    .map(function (r) { return { date: String(r.date).slice(0, 10), high: r.high, low: r.low, close: r.close }; });
  var lastDate = k.length ? k[k.length - 1].date : '', stamp = '收盤 ' + lastDate, provisional = false;
  try {
    var qt = (getQuoteCache() || {})[stock.code];
    if (qt && qt.last > 0 && qt.date && String(qt.date) > lastDate && String(qt.date) <= day) {
      var dow = new Date().getDay();
      provisional = String(qt.date) === day && hm < 1330 && dow >= 1 && dow <= 5;
      k.push({ date: String(qt.date), high: qt.high > 0 ? qt.high : qt.last, low: qt.low > 0 ? qt.low : qt.last, close: qt.last });
      stamp = provisional ? '盤中暫定（' + (qt.time || qt.date) + ' 報價當作收盤）' : '收盤 ' + qt.date;
    } else if (lastDate === day && hm < 1330) { provisional = true; stamp = '盤中暫定（' + day + '）'; }
  } catch (e) { /* 沒有報價就用日K最後一根 */ }
  var bars = opts.week ? bbWeekly_(k) : k;
  var r = bbEvaluate_(bars, { period: opts.period, mult: opts.mult });
  var head = '【' + stock.name + '（' + stock.code + '）布林形態】' + (opts.week ? '週K' : '日K') + '、' + r.opts.period + (opts.week ? ' 週' : ' 日') +
    '、' + r.opts.mult + ' 倍母體標準差；資料時點：' + stamp + '。斜率＝與 5 根前相比的變化 ÷ 今日中軌。';
  if (r.status === 'insufficient') { return head + '\n資料只有 ' + r.have + ' 根，至少要 ' + r.need + ' 根才能判斷，所以算不出形態。\n' + BB_DISCLAIMER; }
  var L = r.levels, f = function (x) { return Math.round(x * 100) / 100; };
  var lines = [head,
    '上軌 ' + f(L.upper) + '、中軌 ' + f(L.mid) + '、下軌 ' + f(L.lower) + '；收盤 ' + f(L.close) + '（最高 ' + f(L.high) + '、最低 ' + f(L.low) + '）',
    '斜率：上軌 ' + bbPct_(r.slopes.upper) + '、中軌 ' + bbPct_(r.slopes.mid) + '、下軌 ' + bbPct_(r.slopes.lower) + '；帶寬 ' + bbPct_(r.bw).slice(1) + '，比 5 根前 ' + bbPct_(r.bwChg),
    '位置：' + r.pos + '（%B ' + f(r.pctB) + '）'];
  if (r.status === 'matched') {
    lines.push('形態：' + r.name + '（白話：' + r.plain + '）');
    lines.push('口訣動作：' + r.action);
  } else {
    lines.push('形態：六種都不符合（不標示）。最接近的是「' + r.nearest.name + '」，差在：' + r.nearest.miss.join('；'));
  }
  lines.push(r.timing.length ? '今日時機：' + r.timing.map(function (x) { return x.text; }).join('；') : '今日時機：沒有觸及口訣的時機點');
  lines.push(BB_DISCLAIMER);
  return lines.join('\n');
}
