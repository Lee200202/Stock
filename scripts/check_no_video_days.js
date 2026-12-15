// v256（2026/12/15 管理者）：同一天多列取完成列；沒有影片的日子 LINE 告訴管理者依據，一天一則。
const assert=require('node:assert/strict'),fs=require('fs'),vm=require('vm');
const G='public-site/gas-source/',read=f=>fs.readFileSync(G+f,'utf8');
const cut=(s,a,b)=>{const i=s.indexOf(a);assert.ok(i>=0,a);return s.slice(i,s.indexOf(b,i+a.length));};
const ts=read('Transcriptstore.gs'),la=read('LineAdmin.gs');
const D='2026/12/16',why='12/16（三） 沒有影片：12/15（二） 的節目預告請假「禮拜三、禮拜四、禮拜五我要請假三天」，請假日 12/16（三）、12/17（四）、12/18（五）；預計 12/21（一） 恢復';
const props={},queued=[];let review=null,status=[],videos=[],hm='1150';
const ctx={String,Number,Date,JSON,encodeURIComponent,fmtDate_:v=>String(v||''),todayStr_:()=>D,whyClosed_:()=>'',LINE_C_:{ink:'#000',muted:'#888'},LINE_ADMIN_FULL_:1500,
 PropertiesService:{getScriptProperties:()=>({getProperty:k=>props[k]||null,setProperty:(k,v)=>{props[k]=v;}})},
 Utilities:{formatDate:()=>hm},lineAdminPushUids_:()=>['u'],lineAdminReviewData_:()=>review,lineAdminPendingFlex_:()=>null,lineParseTaipei_:()=>1,
 readSheetObjects_:()=>status,readSheetFields_:()=>videos,lineQueue_:q=>{queued.push(q);return {created:true,id:q.id};},lineDeliverTick_:()=>{},
 lineMd_:()=>'12/16',fxText_:t=>t,fxHeader_:(a,b)=>a+b,lineAdminBubble_:(h,b)=>({h,b}),lineFlex_:(alt,x)=>({alt,x}),lineAdminCut_:s=>s,lineAdminLine_:(l,v)=>v?l+'：'+v:null};
vm.createContext(ctx);
vm.runInContext(cut(ts,'function bestVideoRow_','function hasTranscriptRecordsOnDate_'),ctx);
vm.runInContext(cut(la,'function lineAdminNoVideoFlex_','/** ① 今日稽核結果'),ctx);
vm.runInContext(cut(la,'function lineAdminReviewFlex_','  var count = function')+'return "REVIEW";}',ctx);
vm.runInContext(cut(la,'function noVideoDone_','/** 裁示結果回報到 LINE'),ctx);
// 兩列取完成列，順序不影響
const wait={'發布日期':D,'處理狀態':'等待中'},done={'發布日期':D,'處理狀態':'完成'};
assert.equal(ctx.bestVideoRow_([wait,done],D),done);assert.equal(ctx.bestVideoRow_([done,wait],D),done);assert.equal(ctx.bestVideoRow_([],D),null);assert.equal(ctx.bestVideoRow_([wait],D),wait);
for(const f of ['SheetService.gs','MailService.gs'])assert.doesNotMatch(read(f),/影片清單'[^\n]*\}\)\[0\]/);
// 一般日子沒有複核紀錄：不送
assert.equal(ctx.lineAdminReviewTick_(),'no-review');
// 雲端沒寫紀錄，也會依取稿流程的紀錄送停播通知，一天一則
status=[{'時間':D+' 11:10:00','類別':'預告停播','說明':why+'。11:10 已查當日頻道無影片，停止密集輪詢，12:00 再確認。'}];
hm='1140';assert.equal(ctx.lineAdminReviewTick_(),'no-review');hm='1146';
assert.equal(ctx.lineAdminReviewTick_(),'queued');assert.equal(queued.length,1);assert.equal(queued[0].id,'admin-none|'+D);assert.equal(queued[0].kind,'admin');
const body=queued[0].messages[0].x.b.join('\n');assert.match(body,/禮拜三、禮拜四、禮拜五我要請假三天/);assert.match(body,/12\/21/);assert.doesNotMatch(body,/已查當日頻道/);assert.match(body,/不會收到每日整理/);assert.match(body,/會員通知/);
assert.equal(ctx.lineAdminReviewTick_(),'sent:none');
review={day:D,summary:{'狀態':'未執行','備註':why},rows:[]};assert.equal(ctx.lineAdminReviewTick_(),'sent:none');assert.equal(queued.length,1);
// 臨時開播：真正的稽核結果仍會送
review={day:D,summary:{'狀態':'已完成'},rows:[]};hm='1300';assert.equal(ctx.lineAdminReviewTick_(),'queued');assert.equal(queued[1].id,'admin|'+D);assert.equal(ctx.lineAdminReviewTick_(),'sent');
// 沒有預告的臨時停播
assert.match(ctx.lineAdminNoVideoNote_([{'時間':D+' 12:00:01','類別':'今日無直播','說明':'探詢 8 次'}],D),/沒有找到事前的請假預告/);
console.log('No-video days: full row wins, admin card cites the announcement once, late show still reviewed passed');
