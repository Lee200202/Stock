const fs=require('fs'),vm=require('vm'),assert=require('node:assert/strict');
const sheet=fs.readFileSync('public-site/gas-source/SheetService.gs','utf8');
const admin=fs.readFileSync('public-site/gas-source/Adminservice.gs','utf8');
const get=sheet.slice(sheet.indexOf('function trackerStaleTradingDays_()'),sheet.indexOf('var AVOID_REOPEN_TRADING_DAYS'));
const set=admin.slice(admin.indexOf('function apiAdminSetTrackerDays('),admin.indexOf('function apiAdminHeldList('));
function env(value){const props=value==null?{}:{TRACKER_STALE_TRADING_DAYS:String(value)};let kicks=0,active=null;const p={getProperty:k=>props[k]??null,setProperties:v=>Object.assign(props,v)};const c={PropertiesService:{getScriptProperties:()=>p},adminAuth_:k=>{if(k!=='test')throw Error('unauthorized');},withLock_:f=>f(),daySyncState_:()=>active,PERFORMANCE_START_DATE:'2026/07/08',dayEditSyncTick_:()=>{kicks++},Logger:{log(){}},Date,JSON};vm.createContext(c);vm.runInContext(get+'\n'+set,c);return {c,props,kicks:()=>kicks,busy:()=>active={status:'處理中'}};}
let e=env();assert.equal(e.c.trackerStaleTradingDays_(),10);
for(const v of ['',0,-1,1.5,61,'15days','NaN']){assert.equal(e.c.apiAdminSetTrackerDays('test',v).ok,false);assert.equal(e.props.TRACKER_STALE_TRADING_DAYS,undefined);}
assert.equal(e.c.apiAdminSetTrackerDays('bad',15).ok,false);assert.equal(e.props.TRACKER_STALE_TRADING_DAYS,undefined);
let r=e.c.apiAdminSetTrackerDays('test',15);assert(r.ok&&r.changed);assert.equal(e.c.trackerStaleTradingDays_(),15);assert(JSON.parse(e.props.dayEditQueueV47)['COST:2026/07/08']);assert.equal(e.kicks(),1);
r=e.c.apiAdminSetTrackerDays('test',15);assert(r.ok&&!r.changed);assert.equal(e.kicks(),1);
e.busy();assert.equal(e.c.apiAdminSetTrackerDays('test',20).ok,false);assert.equal(e.c.trackerStaleTradingDays_(),15);
// Run the real expiry block, including the explicit-close guard; days 10/15 stay open until exceeded.
const a=sheet.indexOf('    if (!lastRound.close) {',sheet.indexOf('var STALE_TRADING_DAYS ='));
const b=sheet.indexOf('    /* v146',a);const expiry=sheet.slice(a,b);
function closeAfter(days,threshold,closed){const c={lastRound:closed?{close:{date:'2026/11/02'},closeKind:'明講賣出'}:{},recs:[{date:'2026/11/01'}],tradingDaysAfter_:()=>days,STALE_TRADING_DAYS:threshold,REVIVE_TRADING_DAYS:30,stat:{autoClosed:0},tr_(){},g:{}};vm.runInNewContext(expiry,c);return c.lastRound;}
assert(!closeAfter(10,10).close);assert(closeAfter(11,10).close);assert(!closeAfter(15,15).close);assert(closeAfter(16,15).close);assert.equal(closeAfter(20,15,true).closeKind,'明講賣出');
for(const raw of ['bad','0','61','1.5'])assert.equal(env(raw).c.trackerStaleTradingDays_(),10);
// v257：第二個期限（可恢復），預設 30，不得短於離場期限；不帶第三個參數時維持原設定。
e=env(15);assert.equal(e.c.trackerReviveTradingDays_(),30);
for(const v of ['',0,1.5,121,14,'30days']){assert.equal(e.c.apiAdminSetTrackerDays('test',15,v).ok,false);assert.equal(e.props.TRACKER_REVIVE_TRADING_DAYS,undefined);}
r=e.c.apiAdminSetTrackerDays('test',15,30);assert(r.ok&&!r.changed);
r=e.c.apiAdminSetTrackerDays('test',15,40);assert(r.ok&&r.changed);assert.equal(r.reviveTradingDays,40);assert.equal(e.c.trackerReviveTradingDays_(),40);assert.equal(e.kicks(),1);
r=e.c.apiAdminSetTrackerDays('test',20);assert(r.ok&&r.changed);assert.equal(e.c.trackerReviveTradingDays_(),40);
r=e.c.apiAdminSetTrackerDays('test',45);assert.equal(r.reviveTradingDays,45);assert.equal(e.c.trackerReviveTradingDays_(),45);
assert.equal(closeAfter(30,15).canRevive,true);assert.equal(closeAfter(31,15).canRevive,false);assert(closeAfter(30,15).close);
// 回合：第 d 天再提到。day(n)＝第 n 個交易日。
const ctx={};vm.createContext(ctx);vm.runInContext(sheet,ctx);
const day=n=>new Date(Date.UTC(2026,0,1+n)).toISOString().slice(0,10).replace(/-/g,'/'),cal=Array.from({length:120},(_,i)=>day(i));
const rec=(n,kind)=>({date:day(n),kind,reason:'',seq:1}),build=(list)=>ctx.buildRounds_(list.map(x=>rec(...x)),cal,{stale:15,revive:30});
for(const kind of ['hold','note','buy'])for(const gap of [15,16,30]){const q=build([[0,'hold'],[5,'hold'],[5+gap,kind]]);assert.equal(q.length,1,kind+gap);assert(!q[0].close);assert.equal((q[0].revived||[]).length,gap>15?1:0);}
let q=build([[0,'hold'],[5,'note'],[36,'note'],[75,'note']]);assert.equal(q.length,1);assert.equal(q[0].close.date,day(5));assert.equal(q[0].closeKind,'逾期未再提及');   // 大江：觀望注意不恢復
for(const kind of ['hold','buy']){q=build([[0,'hold'],[5,'note'],[36,kind]]);assert.equal(q.length,2);assert.equal(q[0].close.date,day(5));assert.equal(q[1].open.date,day(36));assert(!q[1].close);}
q=build([[0,'hold'],[5,'hold'],[25,'avoid'],[40,'hold']]);assert.equal(q[0].close.date,day(5));assert.equal(q[1].open.date,day(40));   // 不碰不算提及
q=build([[0,'hold'],[5,'hold'],[20,'avoid']]);assert.equal(q[0].closeKind,'觀望不碰');
q=build([[0,'hold'],[40,'hold'],[41,'hold']]);assert.equal(q.length,1);assert.equal(q[0].open.date,day(40));assert.equal(JSON.stringify(q.singleDay),JSON.stringify([day(0)]));   // 只有一天的舊回合不成立
q=build([[0,'buy'],[5,'note'],[40,'sell']]);assert.equal(q.length,1);assert.equal(q[0].close.date,day(5));   // 確定離場後才講賣出，不改結算日
assert.equal(ctx.buildRounds_([rec(0,'hold'),rec(90,'note')],cal).length,1);assert(!ctx.buildRounds_([rec(0,'hold'),rec(90,'note')],cal)[0].close);
console.log('Tracker expiry setting: revive window 16-30 restores, over 30 closes, new round needs buy/hold; validation, auth, atomic queue, idempotency, busy guard, exact 10/15-day boundaries and explicit exits passed');
