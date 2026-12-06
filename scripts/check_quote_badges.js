/* 個股量價標籤（v240）的判斷規則回歸：直接取 JavaScript.html 裡的 quoteBadgeView_ 執行，不連網、不讀正式資料。 */
const fs=require('fs');const src=fs.readFileSync(require('path').join(__dirname,'../public-site/gas-source/JavaScript.html'),'utf8');
const a=src.indexOf('  var VOL_CURVE_'),b=src.indexOf('  function renderQuoteBadges_');
eval(src.slice(a,b).replace(/function (\w+)/g,'global.$1=function $1').replace('var VOL_CURVE_','global.VOL_CURVE_'));
const P={show:true,mult:2,days:5,filled:true};
const days=[...Array(6)].map((_,i)=>({date:`2026/12/0${i+1}`.replace('0010','10'),open:100,high:102,low:98,close:100,volume:1000}));
const base=days.slice(0,3).map((r,i)=>({...r,date:`2026/12/0${i+1}`}));
const t=(name,q,rows,exp)=>{const v=quoteBadgeView_(q,rows||base,P);const got=JSON.stringify({vol:v.vol&&[v.vol.hit,+v.vol.ratio.toFixed(2),v.vol.final],gap:v.gap&&[v.gap.dir,v.gap.open,v.gap.adjusted]});const ok=got===JSON.stringify(exp);if(!ok)process.exitCode=1;console.log((ok?'PASS ':'FAIL ')+name+' '+got);};
const Q=(o)=>Object.assign({last:100,prevClose:100,date:'2026/12/04',stamp:'2026/12/04 10:00:00',open:100,high:101,low:99,volume:500},o);
t('10:00 500 lots -> est 1136 ratio 1.14 no hit',Q({}),null,{vol:[false,1.14,false],gap:null});
t('10:00 1000 lots -> ratio 2.27 hit',Q({volume:1000}),null,{vol:[true,2.27,false],gap:null});
t('close 2100 final hit',Q({stamp:'2026/12/04 13:30:00',volume:2100}),null,{vol:[true,2.1,true],gap:null});
t('09:03 too early',Q({stamp:'2026/12/04 09:03:00',volume:900}),null,{vol:null,gap:null});
t('gap up open',Q({open:104,high:106,low:103}),null,{vol:[false,1.14,false],gap:['up',true,false]});
t('gap up filled',Q({open:104,high:106,low:101}),null,{vol:[false,1.14,false],gap:['up',false,false]});
t('gap down open',Q({open:96,high:97,low:95}),null,{vol:[false,1.14,false],gap:['down',true,false]});
t('ex-div: prevClose 95, open 97 is not a gap after adjust (yh 96.9)',Q({prevClose:95,open:96.5,high:96.8,low:96}),null,{vol:[false,1.14,false],gap:null});
t('ex-div real gap up',Q({prevClose:95,open:98,high:99,low:97.5}),null,{vol:[false,1.14,false],gap:['up',true,true]});
t('k>12% skip gap',Q({prevClose:50,open:60,high:61,low:59}),null,{vol:[false,1.14,false],gap:null});
t('provisional today row excluded',Q({}),base.concat([{date:'2026/12/04',open:100,high:101,low:99,close:100,volume:500,_provisional:true}]),{vol:[false,1.14,false],gap:null});
t('previous-day quote: 2 base days, no volume verdict; gap vs day before',Q({date:'2026/12/03',stamp:'2026/12/03 13:30:00',volume:1000,open:104,high:105,low:103.5}),null,{vol:null,gap:['up',true,false]});
// v241：跳空幅度門檻 2%、爆量最低 500 張、新交易日先清空。
const P2={...P,gapPct:2,minLots:500};
const t2=(name,q,exp)=>{const v=quoteBadgeView_(q,base,P2);const got=JSON.stringify({vol:v.vol&&v.vol.hit,gap:v.gap&&[v.gap.dir,+v.gap.pct.toFixed(1)]});const ok=got===JSON.stringify(exp);if(!ok)process.exitCode=1;console.log((ok?'PASS ':'FAIL ')+name+' '+got);};
{const tight=base.map(r=>({...r,high:101}));const v=quoteBadgeView_(Q({open:101.5,high:102,low:101.3}),tight,P2);const ok=!v.gap;if(!ok)process.exitCode=1;console.log((ok?'PASS ':'FAIL ')+'open 101.5 is above yesterday high 101 but only 1.5% from close: no gap '+JSON.stringify(v.gap&&v.gap.pct));
 const w=quoteBadgeView_(Q({open:101.5,high:102,low:101.3}),tight,P);const ok2=!!w.gap;if(!ok2)process.exitCode=1;console.log((ok2?'PASS ':'FAIL ')+'same open with no % bar is still a gap');}
t2('gap 4% passes the 2% bar',Q({open:104,high:106,low:103}),{vol:false,gap:['up',4]});
t2('gap down 4% passes',Q({open:96,high:97,low:95}),{vol:false,gap:['down',-4]});
const thin=[1,2,3].map(i=>({date:`2026/12/0${i}`,open:100,high:102,low:98,close:100,volume:100}));
{const v=quoteBadgeView_(Q({volume:400}),thin,P2);const ok=v.vol&&v.vol.ratio>2&&!v.vol.hit;if(!ok)process.exitCode=1;console.log((ok?'PASS ':'FAIL ')+'400 lots at 9x average is not a spike under the 500-lot floor '+JSON.stringify(v.vol&&[v.vol.hit,+v.vol.ratio.toFixed(1)]));}
{const RD=Date;const at=(iso)=>{global.Date=class extends RD{constructor(...a){if(a.length)super(...a);else super(iso);}static now(){return new RD(iso).getTime();}};};
 const cases=[['Fri 09:10, quote from Thu -> clear','2026-12-04T09:10:00+08:00','2026/12/03',true],['Fri 09:10, quote from today -> keep','2026-12-04T09:10:00+08:00','2026/12/04',false],
   ['Sat, quote from Fri -> keep','2026-12-05T10:00:00+08:00','2026/12/04',false],['Mon 08:00, quote from Fri -> clear','2026-12-07T08:00:00+08:00','2026/12/04',true]];
 cases.forEach(([n,iso,qd,exp])=>{at(iso);const got=badgeDayStale_({date:qd});global.Date=RD;const ok=got===exp;if(!ok)process.exitCode=1;console.log((ok?'PASS ':'FAIL ')+n+' '+got);});}
// v243：首頁卡片用 Worker 看板的精簡基準（前兩根高低收＋近 60 天量）重建日K，判斷要和面板用完整日K一致。
{const s=src.indexOf('  function boardRows_'),e=src.indexOf('  function newerQuote_');eval(src.slice(s,e).replace('function boardRows_','global.boardRows_=function boardRows_'));
 const full=[...Array(8)].map((_,i)=>({date:`2026/11/2${i}`,open:100,high:102+i%3,low:98-i%2,close:100+i%2,volume:900+i*50}));
 // API 看板 v 為股數；面板日 K 與即時報價為張。
 const slim={r:full.slice(-2).map(r=>[r.date,r.high,r.low,r.close]),v:full.map(r=>r.volume*1000)};
 const P3={...P,gapPct:2,minLots:500,days:5};
 const cases=[Q({date:'2026/12/01',stamp:'2026/12/01 10:00:00',volume:1500,open:106,high:107,low:105.5}),
   Q({date:'2026/11/27',stamp:'2026/11/27 13:30:00',volume:3000,open:96,high:97,low:95})];
 cases.forEach((q,i)=>{const a=JSON.stringify(quoteBadgeView_(q,full,P3)),b=JSON.stringify(quoteBadgeView_(q,boardRows_(slim),P3));const ok=a===b;if(!ok)process.exitCode=1;console.log((ok?'PASS ':'FAIL ')+'card board rows match full daily K, case '+(i+1)+(ok?'':' '+a+' vs '+b));});}
// Opening-gap boundaries stay fixed as intraday prices fill the original band.
const assert=require('node:assert/strict');
for(const [name,quote,expected] of [
 ['up untouched',Q({open:104,high:106,low:104}),[102,104,'unfilled',0,102,104]],
 ['up partly filled',Q({open:104,high:106,low:103}),[102,104,'partial',50,102,103]],
 ['up touch fills',Q({open:104,high:106,low:102}),[102,104,'filled',100,null,null]],
 ['up cross clamps fill',Q({open:104,high:106,low:99}),[102,104,'filled',100,null,null]],
 ['down untouched',Q({open:96,high:96,low:95}),[96,98,'unfilled',0,96,98]],
 ['down partly filled',Q({open:96,high:97,low:95}),[96,98,'partial',50,97,98]],
 ['down touch fills',Q({open:96,high:98,low:95}),[96,98,'filled',100,null,null]]
]) {
 const g=quoteBadgeView_(quote,base,P2).gap;
 assert.deepEqual([g.lower,g.upper,g.fillState,g.fillPct,g.remainingLower,g.remainingUpper],expected,name);
 console.log('PASS gap bounds / fill '+name);
}
{
 const g=quoteBadgeView_(Q({prevClose:95,open:98,high:99,low:97.5}),base,P2).gap;
 assert.equal(g.adjusted,true);assert.ok(Math.abs(g.lower-96.9)<1e-8);assert.equal(g.upper,98);
 assert.equal(g.fillState,'partial');assert.ok(Math.abs(g.fillPct-45.45454545)<1e-6);
}
if (process.exitCode) { console.error('quote badge check FAILED'); } else { console.log('quote badges: bounds / partial fill, existing thresholds, volume and new-day clear PASS'); }
