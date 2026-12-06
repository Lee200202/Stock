// v250 布林次級形態：JavaScript.html 的 BB-SUB 段落（ES5）與外部交付的參考模組逐筆比對，
// 並確認八種形態都能被合成資料觸發、合規字詞（無「建議」「果斷」、無 emoji）。離線執行，不連網。
import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import {detectBollingerSubBadges} from './fixtures/bollinger_sub_signals.ref.mjs';

const src = fs.readFileSync(new URL('../public-site/gas-source/JavaScript.html', import.meta.url), 'utf8');
const a = src.indexOf('/* BB-SUB-BEGIN */'), b = src.indexOf('/* BB-SUB-END */');
assert.ok(a >= 0 && b > a, 'JavaScript.html 缺 BB-SUB 段落');
const block = src.slice(a, b);
const ctx = {};
vm.createContext(ctx);
vm.runInContext(block + '; this.bbSubDetect_ = bbSubDetect_; this.BB_SUB_META = BB_SUB_META;', ctx);

// 合規字詞
const words = Object.values(ctx.BB_SUB_META).map(m => m.label + m.note).join('');
assert.ok(!/建議|果斷/.test(words), '次級形態文字不可有「建議」「果斷」');
assert.ok(!/[\u{1F300}-\u{1FAFF}←-⇿☀-➿]/u.test(words), '次級形態文字不可有 emoji、圖示或箭頭');
for (const m of Object.values(ctx.BB_SUB_META)) assert.ok(m.label.length >= 3 && m.label.length <= 4, '標籤 3 至 4 字：' + m.label);

// 決定性亂數產生日K：隨機漫步＋偶發爆量、縮口、V 形與倒 V。
let seed = 20261206;
const rnd = () => { seed = (seed * 1103515245 + 12345) % 2147483648; return seed / 2147483648; };
function series(n) {
  const out = []; let px = 50 + rnd() * 100, vol = 1000 + rnd() * 5000, drift = (rnd() - 0.5) * 0.01, quiet = 0;
  for (let i = 0; i < n; i++) {
    if (rnd() < 0.04) drift = (rnd() - 0.5) * 0.03;
    if (rnd() < 0.03) quiet = 10 + Math.floor(rnd() * 15);
    const sig = quiet > 0 ? 0.004 : 0.02; if (quiet > 0) quiet--;
    const open = px * (1 + (rnd() - 0.5) * sig);
    const close = open * (1 + drift + (rnd() - 0.5) * 2 * sig);
    const high = Math.max(open, close) * (1 + rnd() * sig), low = Math.min(open, close) * (1 - rnd() * sig);
    const v = vol * (0.6 + rnd() * 0.8) * (rnd() < 0.06 ? 2 + rnd() * 3 : 1);
    out.push({date: 'd' + i, open, high, low, close, volume: v}); px = close;
  }
  return out;
}
const SHAPES = ['三線齊上', '開口向上', '三線齊跌', '開口向下', '三線走平', '持續收口', ''];
const ALL = Object.fromEntries(Object.keys(ctx.BB_SUB_META).map(k => [k, true]));
const fired = {}; let checks = 0;
for (let s = 0; s < 120; s++) {
  const bars = series(140);
  for (let i = 46; i < bars.length; i++) {
    const shape = SHAPES[Math.floor(rnd() * SHAPES.length)];
    for (const opt of [{}, {useVolumeFilterForB: false, volMult: 1.8}, {maPeriod: 10}, {maPeriod: 30, volMult: 2.5}]) {
      const win = bars.slice(0, i + 1);
      const ref = detectBollingerSubBadges(win, {shapeName: shape}, opt);
      const mine = ctx.bbSubDetect_(win, shape, opt, ALL);
      const ids = x => x.matches.map(m => m.id).join(',');
      assert.equal(ids(mine), ids(ref), `第 ${s} 組第 ${i} 根（${shape}，${JSON.stringify(opt)}）次級形態不同`);
      assert.equal(mine.primary && mine.primary.id, ref.primary && ref.primary.id);
      if (ref.matches.length) assert.equal(mine.metrics.volRatio, ref.metrics.volRatio);
      for (const m of ref.matches) fired[m.id] = (fired[m.id] || 0) + 1;
      checks++;
    }
  }
}
for (const id of Object.keys(ctx.BB_SUB_META)) assert.ok(fired[id] > 0, id + ' 在合成資料中沒有被觸發，比對不完整');

// 關閉的形態不判
const bars = series(140);
const none = ctx.bbSubDetect_(bars, '三線齊上', {}, {});
assert.equal(none.matches.length, 0, '全部關閉時不應有次級形態');
// 資料不足
assert.equal(ctx.bbSubDetect_(bars.slice(0, 40), '三線齊上', {}, ALL).primary, null);

console.log('布林次級形態檢查通過：', checks, '次比對，觸發次數', JSON.stringify(fired));
