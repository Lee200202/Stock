// v243 個股警示看板：Worker 快照一輪裡的基準與 MIS 報價。全部用假的 Apps Script 與 MIS，不連網。
import {buildAlertBoard, inQuoteWindow, misQuote, taipeiClock} from '../site-api/snapshots.mjs';
let failed = 0;
const check = (name, ok, detail = '') => { if (!ok) failed = 1; console.log((ok ? 'PASS ' : 'FAIL ') + name + (detail ? ' ' + detail : '')); };
const at = iso => Date.parse(iso);
const base = {day: '2026/12/04', at: '2026-12-04T00:30:00.000Z', codes: {
  '2330': {m: 'tse', r: [['2026/12/02', 2350, 2300, 2340], ['2026/12/03', 2320, 2290, 2300]], v: [30000, 25000]},
  '3529': {m: 'otc', r: [['2026/12/02', 2375, 2140, 2170], ['2026/12/03', 2380, 2155, 2360]], v: [1002, 1351]},
  '9999': {m: '', r: [['2026/12/02', 10, 9, 9.5], ['2026/12/03', 10, 9, 9.8]], v: [5, 6]}}};
let gasCalls = 0;
const callBackend = async () => { gasCalls++; return {payload: {ok: true, result: base}}; };
const urls = [];
const misRows = {
  '2330': {c: '2330', z: '2315', y: '2300', o: '2330', h: '2335', l: '2300', v: '26439', d: '20261204', t: '10:05:00'},
  '3529': {c: '3529', z: '-', y: '2360', o: '2595', h: '2595', l: '2595', v: '267', d: '20261204', t: '10:05:00'}};
const fetcher = async url => { urls.push(url); const chans = decodeURIComponent(url.split('ex_ch=')[1].split('&')[0]).split('|');
  const rows = chans.map(c => misRows[c.split('_')[1].split('.')[0]]).filter(Boolean);
  return {status: 200, text: async () => JSON.stringify({msgArray: rows})}; };

check('window: Fri 10:00 Taipei is open', inQuoteWindow(at('2026-12-04T02:00:00Z')));
check('window: Fri 14:00 Taipei is closed', !inQuoteWindow(at('2026-12-04T06:00:00Z')));
check('window: Sat 10:00 Taipei is closed', !inQuoteWindow(at('2026-12-05T02:00:00Z')));
check('taipei day rolls at 16:00 UTC', taipeiClock(at('2026-12-04T16:30:00Z')).day === '2026/12/05');

// 第一輪：沒有舊看板 → 取基準；盤中 → 問 MIS，上市上櫃各一個頻道、未知市場兩個都問。
const t1 = at('2026-12-04T02:05:00Z');
let b = await buildAlertBoard({}, callBackend, null, fetcher, t1);
check('base fetched once', gasCalls === 1 && b.base.day === '2026/12/04');
check('one MIS request for 4 channels', urls.length === 1 && /tse_2330\.tw%7Cotc_3529\.tw%7Ctse_9999\.tw%7Cotc_9999\.tw/.test(urls[0]), urls[0]);
check('2330 quote parsed', b.quotes['2330']?.last === 2315 && b.quotes['2330'].open === 2330 && b.quotes['2330'].stamp === '2026/12/04 10:05:00');
check('no trade price and no previous: skipped', !b.quotes['3529']);

// 第二輪：同一天、基準未滿 3 小時 → 不再問 Apps Script；3529 沒成交價但上一輪有 → 沿用。
b.quotes['3529'] = {last: 2595, date: '2026/12/04'};
misRows['2330'].z = '-'; misRows['2330'].v = '27000';
const b2 = await buildAlertBoard({}, callBackend, b, fetcher, at('2026-12-04T02:10:00Z'));
check('base reused within 3 h', gasCalls === 1);
check('missing z keeps the previous trade price, volume updates', b2.quotes['2330'].last === 2315 && b2.quotes['2330'].volume === 27000);
check('3529 carried price with new open/high/low', b2.quotes['3529'].last === 2595 && b2.quotes['3529'].open === 2595);

// 收盤後：不問 MIS、保留報價；跨日 → 重取基準。
const before = urls.length;
const b3 = await buildAlertBoard({}, callBackend, b2, fetcher, at('2026-12-04T06:30:00Z'));
check('after the close no MIS call, quotes kept; base older than 3 h refetched', urls.length === before && b3.quotes['2330'].last === 2315 && gasCalls === 2);
b3.base = {...b3.base, at: '2026-12-04T15:00:00.000Z'};
await buildAlertBoard({}, callBackend, b3, fetcher, at('2026-12-05T01:00:00Z'));
check('new Taipei day refetches the base', gasCalls === 3);

// MIS 失敗：保留上一輪，不清空。
const bad = async () => ({status: 503, text: async () => ''});
const b4 = await buildAlertBoard({}, callBackend, b2, bad, at('2026-12-04T02:15:00Z'));
check('MIS failure keeps previous quotes', b4.quotes['2330'].last === 2315 && /1\/1 batches failed/.test(b4.report.quotes), b4.report.quotes);
check('yesterday quote is not carried into today', misQuote({c: '1', z: '-', y: '10', o: '10', h: '10', l: '10', v: '1', d: '20261207', t: '09:01:00'}, {last: 9, date: '2026/12/04'}) === null);

if (failed) { console.error('alert board check FAILED'); process.exit(1); }
console.log('alert board: base cadence, MIS batching, carried prices, failure keeps data PASS');
