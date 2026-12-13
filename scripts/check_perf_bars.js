// v255（2026/12/13 管理者）：績效表長條方向——持有檔數、正報酬比例從左往右；平均報酬以中間為 0。
const assert=require('node:assert/strict'),fs=require('fs'),vm=require('vm');
const src=fs.readFileSync('public-site/gas-source/JavaScript.html','utf8');
const a=src.indexOf('  function perfCellBar_('),b=src.indexOf('  function renderPerfTable(',a);
const ctx={Math,Number};vm.createContext(ctx);vm.runInContext(src.slice(a,b),ctx);
const hold=ctx.perfCellBar_(8,8,'--hold');assert.match(hold,/class="cell-bar from-left"/);assert.match(hold,/width:100\.0%/);
const pos=ctx.perfCellBar_(25,100,'--note');assert.match(pos,/from-left/);assert.match(pos,/width:25\.0%/);
const neg=ctx.perfCellBar_(-25,50,'--fall','zero');assert.match(neg,/cell-bar zero neg/);assert.match(neg,/width:25\.0%/);
const up=ctx.perfCellBar_(60,50,'--rise','zero');assert.match(up,/cell-bar zero pos/);assert.match(up,/width:50\.0%/);
assert.equal(ctx.perfCellBar_(null,50,'--rise','zero'),'');
assert.match(src,/perfCellBar_\(r\[ak\], 50, r\[ak\] < 0 \? '--fall' : '--rise', 'zero'\)/);
assert.match(src,/perfCellBar_\(r\.holding, holdMax, '--hold'\)/);assert.match(src,/perfCellBar_\(r\[pk\], 100, '--note'\)/);
const css=fs.readFileSync('public-site/gas-source/TideDesign.html','utf8');
assert.match(css,/#perfTable \.cell-bar\.from-left\{right:auto;left:0;/);
assert.match(css,/#perfTable \.cell-bar\.zero\.pos\{right:auto;left:50%;/);assert.match(css,/#perfTable \.cell-bar\.zero\.neg\{left:auto;right:50%;/);
console.log('Perf bars: holding/positive ratio grow left-to-right, average return centred on zero passed');
