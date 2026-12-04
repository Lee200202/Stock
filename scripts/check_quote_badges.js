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
if (process.exitCode) { console.error('quote badge check FAILED'); } else { console.log('quote badges: volume estimate, gap, fill, ex-dividend adjustment PASS'); }
