// v254（2026/12/11 管理者）：K 線跳空缺口的嚴格定義、部分回補與補滿。
const assert=require('node:assert/strict'),fs=require('fs'),vm=require('vm');
const src=fs.readFileSync('public-site/gas-source/JavaScript.html','utf8');
const a=src.indexOf('  /* K-GAPS-BEGIN'),b=src.indexOf('  /* K-GAPS-END */');
const ctx={};vm.createContext(ctx);vm.runInContext(src.slice(a,b),ctx);
const k=(h,l)=>({high:h,low:l});
// 向上缺口：最低 101 > 前最高 100，之後最低 100.5 進入一部分，未補滿
let g=ctx.kGaps_([k(100,95),k(105,101),k(104,100.5),k(106,102)]);
assert.equal(g.length,1);assert.equal(g[0].dir,'up');assert.deepEqual([g[0].lower,g[0].upper],[100,101]);
assert.equal(g[0].filledAt,-1);assert.deepEqual([g[0].remLower,g[0].remUpper],[100,100.5]);
// 碰到下緣才算補滿
g=ctx.kGaps_([k(100,95),k(105,101),k(103,100)]);assert.equal(g[0].filledAt,2);
// 向下缺口：最高 89 < 前最低 90；之後最高 89.5 部分回補，最高 90 補滿
g=ctx.kGaps_([k(95,90),k(89,85),k(89.5,86),k(90,87)]);
assert.equal(g[0].dir,'down');assert.deepEqual([g[0].lower,g[0].upper],[89,90]);assert.equal(g[0].filledAt,3);
g=ctx.kGaps_([k(95,90),k(89,85),k(89.5,86)]);assert.deepEqual([g[0].remLower,g[0].remUpper],[89.5,90]);assert.equal(g[0].filledAt,-1);
// 價格相等、重疊都不算缺口；缺值跳過
assert.equal(ctx.kGaps_([k(100,95),k(104,100)]).length,0);
assert.equal(ctx.kGaps_([k(100,95),k(99,90)]).length,0);
assert.equal(ctx.kGaps_([k(100,95),{high:null,low:null},k(110,105)]).length,0);
// 連續兩個缺口各自獨立
g=ctx.kGaps_([k(100,95),k(105,101),k(110,106),k(111,107)]);assert.equal(g.length,2);assert.equal(g.map(x=>x.i).join(),'1,2');
assert.match(src,/scheduleKGaps_\(\);\r?\n/);assert.match(src,/subscribeVisibleLogicalRangeChange\(scheduleKGaps_\)/);
assert.doesNotMatch(src,/showFilled/);assert.match(src,/if \(gp\.filledAt >= 0\) return;   \/\/ 已補滿的缺口不畫/);assert.match(src,/var tone = '--muted';/);assert.match(src,/filled: p\.filled === 'show',/);
assert.match(fs.readFileSync('public-site/gas-source/Settings.html','utf8'),/filled: 'hide', vol:/);
const css=fs.readFileSync('public-site/gas-source/Stylesheet.html','utf8');assert.match(css,/canvas\.k-gap-layer \{ position: absolute;[^}]*pointer-events: none/);
console.log('K gaps: strict up/down definition, equal is not a gap, partial fill shrinks, full fill ends, redraw wired passed');
