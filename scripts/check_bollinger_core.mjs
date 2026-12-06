// v244 布林通道形態：Bollinger.gs 與 JavaScript.html 的 BB-CORE 段落必須一字不差，並以合成資料驗證判定規則。
// 規則見 docs/布林通道形態/規格.md 第 0 節（Q4、Q5、R1、Q7、Q9、T1–T3）。離線執行，不連網。
import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import {slimAlertBoard} from '../site-api/snapshots.mjs';

const dir = new URL('../public-site/gas-source/', import.meta.url);
const pick = name => {
  const s = fs.readFileSync(new URL(name, dir), 'utf8').replace(/\r\n/g, '\n');
  const a = s.indexOf('/* BB-CORE-BEGIN */'), b = s.indexOf('/* BB-CORE-END */');
  assert.ok(a >= 0 && b > a, name + ' 缺 BB-CORE 標記');
  assert.equal(s.indexOf('/* BB-CORE-BEGIN */', a + 1), -1, name + ' 有兩段 BB-CORE');
  return s.slice(a, b).split('\n').map(l => l.trim()).join('\n');
};
const gs = pick('Bollinger.gs'), html = pick('JavaScript.html');
assert.equal(html, gs, 'JavaScript.html 與 Bollinger.gs 的 BB-CORE 段落不同');

const ctx = {};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(new URL('Bollinger.gs', dir), 'utf8'), ctx);
const ev = (closes, opts, last) => {
  const bars = closes.map(c => ({close: c, high: c, low: c}));
  if (last) Object.assign(bars[bars.length - 1], last);
  return ctx.bbEvaluate_(bars, opts);
};
const range = (n, f) => Array.from({length: n}, (_, i) => f(i));
const wiggle = i => [0, 0.6, -0.4, 0.3, -0.5][i % 5];

// 資料不足：20 + 5 根以下不判斷
assert.equal(ev(range(24, i => 100 + i)).status, 'insufficient');
assert.equal(ev(range(25, i => 100 + i * 0.5 + wiggle(i))).status, 'matched');

// 三線齊上：穩定上漲、帶寬不變
let r = ev(range(60, i => 100 * Math.pow(1.004, i) + wiggle(i)));
assert.equal(r.key, 'all_up', '穩定上漲應為三線齊上：' + r.key);
assert.equal(r.tone, 'bull');

// 三線齊跌
r = ev(range(60, i => 100 * Math.pow(0.996, i) + wiggle(i)));
assert.equal(r.key, 'all_down', '穩定下跌應為三線齊跌：' + r.key);

// 三線走平：同一組小波動重複
r = ev(range(60, i => 100 + wiggle(i)));
assert.equal(r.key, 'all_flat', '橫盤應為三線走平：' + r.key);

// 持續收口：振幅逐日縮小
r = ev(range(60, i => 100 + (i % 2 ? 1 : -1) * Math.max(0.05, 6 * Math.pow(0.93, i))));
assert.equal(r.key, 'squeeze', '振幅縮小應為持續收口：' + r.key);
assert.equal(r.action, '方向未明，觀望，等突破方向確定');

// 開口向上：橫盤後連續大漲；開口向下：橫盤後連續大跌
r = ev(range(40, i => 100 + wiggle(i) * 0.3).concat([103, 106, 110, 115, 121]));
assert.equal(r.key, 'open_up', '橫盤後急漲應為開口向上：' + r.key);
assert.equal(r.action, '多頭啟動訊號，順勢跟進');
r = ev(range(40, i => 100 + wiggle(i) * 0.3).concat([97, 94, 90, 85, 79]));
assert.equal(r.key, 'open_down', '橫盤後急跌應為開口向下：' + r.key);

// 位置與口訣（Q7、Q9）：三線齊上近中軌 → 中軌建倉，且今日最低觸及中軌 → 中軌建倉時機（T1）
const up = range(60, i => 100 * Math.pow(1.004, i) + wiggle(i));
let s = ctx.bbSeries_(up.map(c => ({close: c})), 20, 2), cur = s[s.length - 1];
r = ev(up, null, {low: cur.mid * 0.999});
assert.equal(r.key, 'all_up');
assert.ok(r.timing.some(t => t.kind === 'mid_buy') === (up[up.length - 1] >= cur.mid), '中軌建倉時機判斷');
// 上軌觸及與沿軌強勢（T2）
r = ev(up, null, {high: cur.upper * 1.01});
assert.ok(r.timing.some(t => t.kind === 'up_trim'), '觸及上軌應有上軌減倉時機');

// 位置邊界
assert.equal(ctx.bbPos_(1.2).label, '上軌之上');
assert.equal(ctx.bbPos_(0.9).label, '近上軌');
assert.equal(ctx.bbPos_(0.5).label, '近中軌');
assert.equal(ctx.bbPos_(0.7).label, '軌道之間');
assert.equal(ctx.bbPos_(0.1).label, '近下軌');
assert.equal(ctx.bbPos_(-0.1).label, '下軌之下');
assert.equal(ctx.bbAction_('all_down', 0.5), '中軌止盈：反彈到中軌附近先出場');
assert.equal(ctx.bbAction_('all_down', 0.3), '下跌趨勢，不追');
assert.equal(ctx.bbAction_('all_flat', 0.1), '下軌低吸');
// v2.2 兩項口訣細化：只改動作文字，形態不變
assert.equal(ctx.bbAction_('all_up', 0.9), '上軌減倉：分批獲利了結');
assert.equal(ctx.bbAction_('all_up', 0.93, {sm: 0.0178, bwRatio: 1.15}), '上軌分批減倉（強勢沿軌，留底倉設移動停利）');
assert.equal(ctx.bbAction_('all_up', 0.93, {sm: 0.015, bwRatio: 1.15}), '上軌減倉：分批獲利了結');
assert.equal(ctx.bbAction_('all_up', 0.93, {sm: 0.02, bwRatio: 0.98}), '上軌減倉：分批獲利了結');
assert.equal(ctx.bbAction_('all_up', 0.5, {sm: 0.02, bwRatio: 1.2}), '中軌建倉：回到中軌附近可分批布局');
assert.equal(ctx.bbAction_('open_down', -0.04, {bw: 0.477}), '急殺末端超賣，提防反抽（勿追空）');
assert.equal(ctx.bbAction_('open_down', 0.05, {bw: 0.30}), '急殺末端超賣，提防反抽（勿追空）');
assert.equal(ctx.bbAction_('open_down', 0.06, {bw: 0.40}), '空頭訊號，離場保本');
assert.equal(ctx.bbAction_('open_down', -0.1, {bw: 0.29}), '空頭訊號，離場保本');
assert.equal(ctx.bbAction_('open_down', -0.1), '空頭訊號，離場保本');

// 開口啟動日（T3）：收口後收盤突破上軌、帶寬轉寬
const sq = range(60, i => 100 + (i % 2 ? 1 : -1) * Math.max(0.05, 6 * Math.pow(0.93, i)));
r = ev(sq.concat([103]));
assert.equal(r.launch, 'up', '收口後突破上軌應為開口啟動日');
assert.ok(r.squeezeBefore);

// 都不符合時要說明最接近的形態
r = ev(range(60, i => 100 + i * 0.05 + (i > 50 ? (i - 50) * 0.4 : 0) + wiggle(i) * 2));
if (r.status === 'none') assert.ok(r.nearest && r.nearest.name && r.nearest.miss.length, '不符合時應附最接近形態');

// 參數：短線 10 / 1.9
r = ev(range(30, i => 100 * Math.pow(1.004, i) + wiggle(i)), {period: 10, mult: 1.9});
assert.equal(r.opts.period, 10);
assert.equal(r.opts.mult, 1.9);

// 週K分組：週一為一週的開始
assert.equal(ctx.bbWeekKey_('2026/12/06'), '2026/11/30');
assert.equal(ctx.bbWeekKey_('2026/12/07'), '2026/12/07');
const wk = ctx.bbWeekly_([{date: '2026/12/03', high: 2, low: 1, close: 1.5}, {date: '2026/12/04', high: 3, low: 1.2, close: 2.5}, {date: '2026/12/07', high: 4, low: 2, close: 3}]);
assert.equal(wk.length, 2);
assert.deepEqual([wk[0].high, wk[0].low, wk[0].close], [3, 1, 2.5]);

// 問句參數
assert.equal(ctx.bbQueryOpts_('2330 週K 布林').week, true);
assert.equal(ctx.bbQueryOpts_('短線布林').period, 10);
assert.equal(ctx.bbQueryOpts_('用 30 日 2.5 倍算').mult, 2.5);

// Worker：沒開布林的訪客拿不到序列；開了而且手上已有同一份底稿也不重送
const board = {base: {at: 'A', day: '2026/12/06', codes: {2330: {m: 'tse', r: [], v: [1], c: [1, 2], w: [1], wk: 'x', wh: 1, wl: 1}}}, quotes: {}, quotesAt: null};
assert.equal(slimAlertBoard(board, false).base.codes[2330].c, undefined);
assert.deepEqual(slimAlertBoard(board, false).base.codes[2330].v, [1]);
assert.deepEqual(slimAlertBoard(board, true).base.codes[2330].c, [1, 2]);
assert.equal(slimAlertBoard(board, true).base.boll, true);

// 前端：預設關閉、大盤不標、卡片標記可點開說明
const js = fs.readFileSync(new URL('JavaScript.html', dir), 'utf8');
const st = fs.readFileSync(new URL('Settings.html', dir), 'utf8');
assert.match(st, /BOLL_DEF = \{ show: 'off'/, '布林形態預設要關閉');
assert.match(st, /seg\('bb-show', '布林形態'/, '齒輪第一欄要有布林形態開關');
assert.match(js, /isCode\(currentCode\)/, '面板只標個股');
assert.match(js, /apiGetAlertBoard\('boll', BOLL_AT\)/, '開了布林才要序列');
console.log('布林通道形態：核心一致、判定案例、Worker 精簡與前端契約通過');
