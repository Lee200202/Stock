/* 盤中快照只記今天、20 分鐘內的報價（v240r1）。
   取 Cachebuilder.gs 的 snapshotIntradayJob 與 aggregateSnapshotJob、Quoteservice.gs 的 quoteStampParts_／quoteAgeMin_ 原樣執行，
   試算表與時間都用假的；不連網、不讀正式資料。重現 12/01 的錯誤：開盤時快取還是前一天的收盤報價。 */
const fs = require('fs'), path = require('path');
const dir = path.join(__dirname, '../public-site/gas-source');
const src = (f) => fs.readFileSync(path.join(dir, f), 'utf8');
function grab(text, name) {
  const i = text.indexOf('function ' + name + '(');
  if (i < 0) throw new Error('missing ' + name);
  let depth = 0, j = text.indexOf('{', i);
  for (let k = j; k < text.length; k++) {
    if (text[k] === '{') depth++;
    else if (text[k] === '}' && --depth === 0) return text.slice(i, k + 1);
  }
  throw new Error('unbalanced ' + name);
}
const cb = src('Cachebuilder.gs'), qs = src('Quoteservice.gs');

let NOW = new Date('2026-12-01T09:05:00+08:00');
const pad = (n) => String(n).padStart(2, '0');
const Utilities = { formatDate(d, tz, f) {
  const t = new Date(d.getTime() + 8 * 3600e3);
  const map = { yyyy: t.getUTCFullYear(), MM: pad(t.getUTCMonth() + 1), dd: pad(t.getUTCDate()), HH: pad(t.getUTCHours()), mm: pad(t.getUTCMinutes()), ss: pad(t.getUTCSeconds()) };
  return f.replace(/yyyy|MM|dd|HH|mm|ss/g, (k) => map[k]);
} };
const RealDate = Date;
global.Date = class extends RealDate { constructor(...a) { if (a.length) super(...a); else super(NOW.getTime()); } static now() { return NOW.getTime(); } };
const TZ = 'Asia/Taipei', pad2_ = pad;
let CACHE_QUOTES = {}, SNAP = [], HOURLY = [];
const sheet = (rows) => ({
  getLastRow: () => rows.length + 1,
  getLastColumn: () => 5,
  getRange: (r, c, n, w) => ({ setNumberFormat() {}, setValues(v) { v.forEach((x) => rows.push(x)); }, clearContent() { rows.length = 0; }, getValues: () => rows.map((x) => x.slice()) }),
  getDataRange: () => ({ getValues: () => [['h']].concat(rows) }),
  deleteRow() {}
});
const env = {
  Utilities, TZ, pad2_, Date: global.Date,
  isTradingNow_: () => true, trackedCodes_: () => ['2317', '2330'], getQuoteCache: () => CACHE_QUOTES,
  withLock_: (f) => f(), getSheet_: (n) => n === '盤中快照' ? sheet(SNAP) : sheet(HOURLY),
  todayStr_: () => Utilities.formatDate(new Date(), TZ, 'yyyy/MM/dd'),
  fmtDate_: (v) => v, hourSlot_: (v) => String(v),
  readSnapshotRows_: () => SNAP.map((r) => ({ date: r[0], time: r[1], code: r[2], price: r[3], cumVolume: r[4] })),
  kcDrop_() {}, Logger: { log() {} }, _HK_INDEX: null
};
const code = [grab(qs, 'quoteStampParts_'), grab(qs, 'quoteAgeMin_'), grab(cb, 'snapshotIntradayJob'), grab(cb, 'aggregateSnapshotJob')].join('\n');
const run = new Function(...Object.keys(env), code + '\nreturn {snapshotIntradayJob, aggregateSnapshotJob};')(...Object.values(env));

let failed = 0;
const check = (name, ok, detail) => { if (!ok) failed = 1; console.log((ok ? 'PASS ' : 'FAIL ') + name + (detail ? ' ' + detail : '')); };

// 09:05：2317 還是前一天收盤（11/30 全日 72035 張）；2330 已有今天的報價。
CACHE_QUOTES = {
  '2317': { last: 226.5, volume: 72035, date: '2026/11/30', stamp: '2026/11/30 13:30:00' },
  '2330': { last: 1450, volume: 3000, date: '2026/12/01', stamp: '2026/12/01 09:04:30' }
};
run.snapshotIntradayJob();
check('previous-day quote is not written at the open', !SNAP.some((r) => r[2] === '2317'), JSON.stringify(SNAP));
check('today\'s fresh quote is written', SNAP.some((r) => r[2] === '2330' && r[4] === 3000));

// 09:40 與 10:30：2317 換成今天的報價；2330 的報價停在 09:39，10:30 時已是 51 分鐘前，不寫。
NOW = new Date('2026-12-01T09:40:00+08:00');
CACHE_QUOTES['2317'] = { last: 227, volume: 9000, date: '2026/12/01', stamp: '2026/12/01 09:39:50' };
CACHE_QUOTES['2330'] = { last: 1452, volume: 8000, date: '2026/12/01', stamp: '2026/12/01 09:39:00' };
run.snapshotIntradayJob();
NOW = new Date('2026-12-01T10:30:00+08:00');
CACHE_QUOTES['2317'] = { last: 228, volume: 15000, date: '2026/12/01', stamp: '2026/12/01 10:29:40' };
run.snapshotIntradayJob();
check('quote older than 20 minutes is skipped', !SNAP.some((r) => r[2] === '2330' && r[1] === '10:30') && SNAP.some((r) => r[2] === '2330' && r[1] === '09:40'));

NOW = new Date('2026-12-01T13:45:00+08:00');
run.aggregateSnapshotJob();
const bars = HOURLY.filter((r) => r[2] === '2317').map((r) => [r[1], r[7]]);
check('hourly volume comes from today only', JSON.stringify(bars) === JSON.stringify([['09:00', 9000], ['10:00', 6000]]), JSON.stringify(bars));

// 改版前已寫進表的舊列：09:00 那筆是前一天的全日量，聚合時要因「累計量倒退」被丟掉。
SNAP.length = 0; HOURLY.length = 0;
SNAP.push(['2026/12/01', '09:00', '2317', 226.5, 72035], ['2026/12/01', '09:05', '2317', 227, 3000],
          ['2026/12/01', '10:05', '2317', 228, 9000], ['2026/12/01', '13:25', '2317', 229, 80000]);
run.aggregateSnapshotJob();
const fixed = HOURLY.filter((r) => r[2] === '2317').map((r) => [r[1], r[3], r[7]]);
check('stale row already in the sheet is dropped by the monotone rule', JSON.stringify(fixed) === JSON.stringify([['09:00', 227, 3000], ['10:00', 228, 6000], ['13:00', 229, 71000]]), JSON.stringify(fixed));

global.Date = RealDate;
if (failed) { console.error('snapshot freshness check FAILED'); process.exitCode = 1; }
else { console.log('snapshot freshness: previous-day and stale quotes stay out of the hourly bars PASS'); }
