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
// 2026/12/15 管理者：沒有預告時，11:40 的「未執行」不能直接說沒有影片，要等約 12:00 的正式確認
{
 const early='今日無影片：11:40 時影片清單沒有今天的逐字稿，也沒有抓到影片的列；GitHub 逐字稿抓取今天 執行 2 次（完成 2 次）';
 const fresh=(note)=>{delete props.LINE_ADMIN_REVIEW_DAY;queued.length=0;review={day:D,summary:{'狀態':'未執行','備註':note||early},rows:[]};status=[];videos=[];};
 const text=()=>JSON.stringify(queued[0].messages);
 fresh();hm='1141';assert.equal(ctx.lineAdminReviewTick_(),'wait:no-video');assert.equal(queued.length,0);assert.ok(!props.LINE_ADMIN_REVIEW_DAY);
 hm='1205';status=[{'時間':D+' 12:01:00','類別':'今日無直播','說明':D+' 探詢 1 次，未找到今日公開節目'}];
 assert.equal(ctx.lineAdminReviewTick_(),'queued');assert.match(text(),/今天沒有影片/);assert.doesNotMatch(text(),/11:40/);assert.equal(ctx.lineAdminReviewTick_(),'sent:none');
 // 影片晚上架：不說沒有影片；正在整理、已完成都算；之後補做的稽核仍會送
 for(const st of ['處理中','完成']){fresh();hm='1210';videos=[{'發布日期':D,'處理狀態':st}];assert.equal(ctx.lineAdminReviewTick_(),'queued');assert.match(text(),/影片在 11:40 之後才抓到/);assert.doesNotMatch(text(),/今天沒有影片/);}
 review={day:D,summary:{'狀態':'已完成'},rows:[]};assert.equal(ctx.lineAdminReviewTick_(),'queued');assert.equal(queued[1].id,'admin|'+D);
 // 一直無法確認：不猜停播，也不無聲無息
 fresh();hm='1525';assert.equal(ctx.lineAdminReviewTick_(),'wait:no-video');hm='1531';assert.equal(ctx.lineAdminReviewTick_(),'queued');assert.match(text(),/還沒能確認今天停播/);assert.doesNotMatch(text(),/今天沒有影片/);
 // 有預告：11:40 直接送，附原句；昨天的停播紀錄不能當今天的依據
 fresh(why);hm='1141';status=[{'時間':D+' 11:10:00','類別':'預告停播','說明':why+'。11:10 已查當日頻道無影片'}];assert.equal(ctx.lineAdminReviewTick_(),'queued');assert.match(text(),/我要請假三天/);
 fresh();hm='1210';status=[{'時間':'2026/12/15 12:01:00','類別':'今日無直播','說明':'x'}];assert.equal(ctx.lineAdminReviewTick_(),'wait:no-video');
 // 和停播無關的未執行原因照舊
 fresh('雲端環境變數未設定');hm='1141';assert.equal(ctx.lineAdminReviewTick_(),'queued');assert.match(text(),/雲端環境變數未設定/);
}
console.log('No-video days: full row wins, admin card cites the announcement once, late show still reviewed passed');
