/* 歷史 60 分 K 補資料（v240r2）的回歸：取 Marketservice.gs 的 backfillHourlyHistoryJobRun_ 與 missingHourlyRanges_、
   Cachebuilder.gs 的 missingKDateRanges_ 原樣執行，富果與試算表都用假的；不連網、不讀正式資料。
   重現的錯誤：同一檔的缺口分成好幾段，其中一段整段無成交、富果回 404，整檔就被丟進「來源無資料」，其他段抓到的K棒也沒存。 */
const fs = require('fs'), path = require('path');
const dir = path.join(__dirname, '../public-site/gas-source');
const src = (f) => fs.readFileSync(path.join(dir, f), 'utf8');
function grab(text, name) {
  const i = text.indexOf('function ' + name + '(');
  if (i < 0) throw new Error('missing ' + name);
  let depth = 0;
  for (let k = text.indexOf('{', i); k < text.length; k++) {
    if (text[k] === '{') depth++;
    else if (text[k] === '}' && --depth === 0) return text.slice(i, k + 1);
  }
  throw new Error('unbalanced ' + name);
}
const ms = src('Marketservice.gs'), cb = src('Cachebuilder.gs');
const NOW = new Date('2026-12-04T19:15:00+08:00');
const pad = (n) => String(n).padStart(2, '0');
const Utilities = {
  formatDate(d, tz, f) {
    const t = new Date(d.getTime() + 8 * 3600e3);
    const map = { yyyy: t.getUTCFullYear(), MM: pad(t.getUTCMonth() + 1), dd: pad(t.getUTCDate()), HH: pad(t.getUTCHours()), mm: pad(t.getUTCMinutes()), ss: pad(t.getUTCSeconds()) };
    return f.replace(/yyyy|MM|dd|HH|mm|ss/g, (k) => map[k]);
  },
  sleep() {}
};
const RealDate = Date;
global.Date = class extends RealDate { constructor(...a) { if (a.length) super(...a); else super(NOW.getTime()); } static now() { return NOW.getTime(); } };
const props = {};
let lockFree = true, continues = 0;
const P = { getProperty: (k) => props[k] ?? null, setProperty: (k, v) => { props[k] = String(v); }, deleteProperty: (k) => { delete props[k]; } };
const sheetRows = {};   // code -> [code, stamp, json, source, status]
const state = () => ({ sheet: null, by: Object.fromEntries(Object.entries(sheetRows).map(([c, v]) => [c, { values: v }])), next: 2 });
const saved = {};
const calls = [];
// 2317：既有資料 11/27、12/01、12/03 完整，缺 11/30 與 12/02 兩段。11/30 有成交；12/02 假設整段無成交（富果回 404）。
const DATA = { '2026-11-30': true };
let busyOnce = false;
function fugleFetch_(p) {
  if (busyOnce) { busyOnce = false; throw new Error('行情請求忙碌，稍後由快取接續'); }
  const m = p.match(/from=(\d{4}-\d{2}-\d{2})&to=(\d{4}-\d{2}-\d{2})/);
  calls.push(m[1] + '~' + m[2]);
  const days = Object.keys(DATA).filter((d) => d >= m[1] && d <= m[2]);
  if (!days.length) { const e = new Error('Fugle HTTP 404'); e.httpCode = 404; throw e; }
  return { data: days.flatMap((d) => ['09', '10', '11', '12', '13'].map((h) => ({ date: d + 'T' + h + ':00:00.000+08:00', open: 226, high: 227, low: 225, close: 226.5, volume: 1000 }))) };
}
const env = {
  Utilities, TZ: 'Asia/Taipei', Date: global.Date,
  PropertiesService: { getScriptProperties: () => P },
  LockService: { getScriptLock: () => ({ tryLock: () => lockFree, releaseLock() {} }) },
  ScriptApp: { getProjectTriggers: () => [], newTrigger: () => ({ timeBased: () => ({ after: () => ({ create() {} }) }) }), deleteTrigger() {} },
  whyClosed_: () => '', hasFugle_: () => true, trackedCodes_: () => ['2317'],
  hourHistorySheetState_: state, fugleHistPace_() {}, fugleFetch_,
  saveHourHistory_: (st, code, bars, status) => { saved[code] = { bars, status }; },
  isMarketHoliday_: () => false, Logger: { log() {} }, scheduleHourlyContinue_() { continues++; }
};
const full = (d, px) => ['09:00', '10:00', '11:00', '12:00', '13:00'].map((h) => [d + ' ' + h, px, px + 1, px - 1, px + 0.5, 900]);
sheetRows['2317'] = ['2317', '2026/12/03 19:20:00', JSON.stringify(full('2026/11/27', 225).concat(full('2026/12/01', 226), full('2026/12/03', 228))), 'Fugle historical 60m（張）', '完成'];
const code = [grab(cb, 'validDailyK_'), grab(cb, 'missingKDateRanges_'), grab(ms, 'missingHourlyRanges_'), grab(ms, 'backfillHourlyHistoryJobRun_')].join('\n');
const run = new Function(...Object.keys(env), code + '\nreturn backfillHourlyHistoryJobRun_;')(...Object.values(env));
run(true, true);
const afterRun = props.hourHistoryProgress, firstSaved = saved['2317'];
// 鎖被其他排程佔用：不能靜默結束，要記原因並排續跑。
lockFree = false; continues = 0;
run(true, true);
const busy = props.hourHistoryProgress;
// 補資料途中行情鎖忙碌：這檔不記成待補，停在原處、排續跑。
lockFree = true; continues = 0; busyOnce = true; delete saved['2317']; delete props.hourHistoryCursor; delete props.hourHistoryTally;
run(true, true);
const paused = props.hourHistoryProgress, pausedCursor = props.hourHistoryCursor || '';
global.Date = RealDate;

let failed = 0;
const check = (name, ok, detail) => { if (!ok) failed = 1; console.log((ok ? 'PASS ' : 'FAIL ') + name + (detail ? ' ' + detail : '')); };
const s = firstSaved;
const days = s ? [...new Set(s.bars.map((b) => b[0].slice(0, 10)))] : [];
check('two ranges are requested', calls.length === 2, JSON.stringify(calls));
check('bars from the range with trades are saved', !!s && days.includes('2026/11/30'), JSON.stringify({ days, status: s && s.status }));
check('code is not labelled 來源無資料', !!s && s.status === '完成', s && s.status);
check('summary counts added bars', /新增 \d+ 根/.test(afterRun || ''), afterRun);
check('busy lock is recorded and retried', /^未開始/.test(busy || '') && continues === 1 && props.hourHistoryForce === 'true', busy);
check('busy quote lock pauses instead of failing the code', /^暫停/.test(paused || '') && continues === 1 && !/2317/.test(pausedCursor) && !saved['2317'], JSON.stringify({ paused, pausedCursor }));
if (failed) { console.error('hourly backfill check FAILED'); process.exitCode = 1; }
else { console.log('hourly backfill: a no-trade 404 range no longer discards the other ranges PASS'); }
