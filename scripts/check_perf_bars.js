// v255r1（2026/12/13 管理者）：績效表三欄長條最長長度一致、數字靠最右；平均報酬零線依資料放。
const assert=require('node:assert/strict'),fs=require('fs'),vm=require('vm');
const src=fs.readFileSync('public-site/gas-source/JavaScript.html','utf8');
const a=src.indexOf('  function perfBarScale_('),b=src.indexOf('  function renderPerfTable(',a);
const ctx={Math,Number,isFinite};vm.createContext(ctx);vm.runInContext(src.slice(a,b),ctx);
const rows=[{holding:17,avg:-26.84,pos:30},{holding:8,avg:1.21,pos:64.7},{holding:10,avg:-5,pos:null}];
const sc=ctx.perfBarScale_(rows,'avg','pos');
assert.equal(sc.hold,17);assert.equal(sc.ratio,64.7);assert.equal(sc.far,26.84);
const frac=26.84/(26.84+1.21);assert.ok(Math.abs(sc.frac-frac)<1e-9);assert.ok(Math.abs(sc.zero-frac)<1e-9);
const w=html=>Number(html.match(/width:([\d.]+)%/)[1]),l=html=>Number(html.match(/left:([\d.]+)%;width/)[1]);
const h=ctx.perfCellBar_(17,sc.hold,'--hold',sc),p=ctx.perfCellBar_(64.7,sc.ratio,'--note',sc),n=ctx.perfCellBar_(-26.84,0,'--fall',sc,'zero');
// 三欄最長長度一致
assert.equal(w(h),w(p));assert.equal(w(h),w(n));assert.ok(Math.abs(w(h)-frac*100)<0.01);
// 負值收在零線、正值從零線往右
assert.ok(Math.abs(l(n)+w(n)-sc.zero*100)<0.02);assert.match(n,/class="pbar-zero" style="left:/);
const up=ctx.perfCellBar_(1.21,0,'--rise',sc,'zero');assert.ok(Math.abs(l(up)-sc.zero*100)<0.02);assert.ok(Math.abs(l(up)+w(up)-100)<0.05);
// 全是負值：零線靠最右、最長 = 整條
const s2=ctx.perfBarScale_([{holding:8,avg:-25,pos:0},{holding:8,avg:-20,pos:0}],'avg','pos');assert.equal(s2.zero,1);assert.equal(s2.frac,1);
assert.match(ctx.perfCellBar_(null,1,'--x',sc),/pbar-track/);
assert.match(src,/perfCellBar_\(r\[ak\], 0, r\[ak\] < 0 \? '--fall' : '--rise', sc, 'zero'\)/);
const css=fs.readFileSync('public-site/gas-source/TideDesign.html','utf8');
assert.match(css,/#perfTable \.pbar-track\{position:absolute;left:8px;right:calc\(var\(--pnum\) \+ 10px\)/);
assert.match(fs.readFileSync('public-site/gas-source/Stylesheet.html','utf8'),/#perfTable td:first-child \{ width: 19%; \}/);
console.log('Perf bars: equal max length across columns, data-placed zero line, numbers right of the track passed');
