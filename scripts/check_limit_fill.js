// v253（2026/12/11 管理者）：漲停、跌停塗滿紅底／綠底。漲跌停價依台股升降單位計算，成交價等於它才標。
const assert=require('node:assert/strict'),fs=require('fs'),vm=require('vm');
const src=fs.readFileSync('public-site/gas-source/JavaScript.html','utf8');
const a=src.indexOf('  function tickCents_('),b=src.indexOf('  function quoteMillis(',a);
const ctx={Math,Number,String};vm.createContext(ctx);vm.runInContext(src.slice(a,b),ctx);
const L=(c,p)=>{const r=ctx.limitPrices_(c,p);return [r.up,r.down];};
// 升降單位邊界（股票）
assert.deepEqual(L('2303',77.4),[85.1,69.7]);
assert.deepEqual(L('1234',9.5),[10.45,8.55]);
assert.deepEqual(L('1234',45.6),[50.1,41.05]);
assert.deepEqual(L('1234',460),[506,414]);
assert.deepEqual(L('1234',95),[104.5,85.5]);
assert.deepEqual(L('3443',6800),[7480,6120]);
assert.deepEqual(L('1234',920),[1010,828]);
// ETF：50 元以上 0.05
assert.deepEqual(L('0050',62.35),[68.55,56.15]);
assert.deepEqual(L('00981A',12.34),[13.57,11.11]);
assert.equal(ctx.limitCls_('2303',85.1,77.4),'lim-up');
assert.equal(ctx.limitCls_('2303',69.7,77.4),'lim-down');
assert.equal(ctx.limitCls_('2303',85.0,77.4),'');
assert.equal(ctx.limitCls_('2303',80,null),'');
const el={className:'px r down lim-up'};ctx.limMark_(el,'lim-down');assert.equal(el.className,'px r down lim-down');ctx.limMark_(el,'');assert.equal(el.className,'px r down');
const css=fs.readFileSync('public-site/gas-source/Stylesheet.html','utf8');
assert.match(css,/\.lim-up \{ background: var\(--rise\) !important; \}/);assert.match(css,/\.lim-down \{ background: var\(--fall\) !important; \}/);
console.log('Limit fill: TW tick sizes, ETF ticks, exact-hit only, class swap, filled CSS passed');
