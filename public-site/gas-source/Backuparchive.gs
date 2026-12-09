/** 私人備份封存：驗證複本後，才能移除原備份分頁。 */
var BACKUP_ARCHIVE_HEADER_=['來源試算表','來源分頁ID','原分頁名稱','來源SHA256','備份分頁ID','備份名稱','核對時間','資料列數','資料欄數','公式格數','類型','狀態','內容位元組'];
/* 2026/12/09 管理者：舊備份檔在 466 萬格就被 Google 擋下「Document is too large」——Google 的上限是 1,000 萬格或 100MB 內容，
   格數還沒到、內容先滿（一份「逐字稿判讀稽核」就約 53MB）。改成：
   1. 換新檔同時看格數和內容量，任一接近上限（950 萬格／60MB）就新增一個備份檔接手；舊檔保留不動（11/12：雲端硬碟資料不刪，也不自動清理）。
   2. 快照時仍被 Google 以檔案太大擋下：當場換新檔，在新檔重做同一份。
   3. 同一天同一張表只留第一份（當天任何修改前的還原點）；同一天再改，沿用那一份，不再整張複製。
   4. 「逐字稿判讀稽核」「影片清單」只備份要改的那一天的列，其他日期在先前的備份裡已有，不重複貼。
   換新檔時寄信給管理者，寫明新檔怎麼接上 Apps Script 與 GitHub。 */
var BACKUP_ARCHIVE_ROTATE_BYTES_=60000000;
var BACKUP_ARCHIVE_DAY_TABLES_={'逐字稿判讀稽核':'影片日期','影片清單':'發布日期'};
var BACKUP_ARCHIVE_FULL_=/too large|above the limit of|文件(?:太大|過大)|超過分卷門檻/i;
function backupArchiveUtf8Bytes_(text){
  text=String(text||'');var n=0;
  for(var i=0;i<text.length;i++){var c=text.charCodeAt(i);n+=c<0x80?1:c<0x800?2:(c>=0xD800&&c<0xE000)?2:3;}
  return n;
}
function backupArchiveDay_(v){
  if(v&&typeof v.getTime==='function'){return Utilities.formatDate(v,'Asia/Taipei','yyyy/MM/dd');}
  var m=String(v||'').match(/(\d{4})[\/-](\d{1,2})[\/-](\d{1,2})/);
  return m?m[1]+'/'+('0'+m[2]).slice(-2)+'/'+('0'+m[3]).slice(-2):'';
}
/** 備份檔目前的內容量：目錄第 13 欄記每份的位元組；舊列沒記的，讀一次那份備份算出來再補記。 */
function backupArchiveBytes_(archive){
  var index=archive.getSheetByName('備份目錄');if(!index){return 0;}
  if(String(index.getRange(1,13).getValue())!=='內容位元組'){index.getRange(1,13).setValue('內容位元組');}
  var rows=index.getDataRange().getValues(),total=0;
  for(var i=1;i<rows.length;i++){
    if(/^已清理/.test(String(rows[i][11]))){continue;}
    var b=Number(rows[i][12]);
    if(!(b>0)){
      var sheet=archive.getSheetById(Number(rows[i][4]));
      b=sheet?backupArchiveUtf8Bytes_(JSON.stringify(sheet.getDataRange().getValues())):0;
      if(sheet){index.getRange(i+1,13).setValue(b);}
    }
    total+=b;
  }
  return total;
}
/** 同一天同一張表（同類型）已有核對完成的備份就沿用，回傳那一列；沒有回傳 null。 */
function backupArchiveSameDay_(archive,rows,sourceId,sheetId,kind,hash){
  var today=backupArchiveDay_(nowStamp_());
  for(var i=1;i<rows.length;i++){
    var r=rows[i];
    if(String(r[0])!==sourceId||String(r[1])!==String(sheetId)||String(r[10])!==kind||!/^核對完成/.test(String(r[11]))){continue;}
    if(String(r[3])!==hash&&backupArchiveDay_(r[6])!==today){continue;}
    var copy=archive.getSheetById(Number(r[4]));
    if(copy){return {row:r,indexRow:i+1,copy:copy};}
  }
  return null;
}
function isArchiveBackupName_(name){return /^(?:備份_|持股備份_|影片整併備份-)/.test(String(name||''));}
function backupArchiveBook_(){
  var p=PropertiesService.getScriptProperties(),id=p.getProperty('BACKUP_SPREADSHEET_ID');
  if(!id){throw new Error('尚未建立獨立備份試算表，請由擁有者執行 setupBackupArchive；本次不寫入');}
  var source=getSS_();
  if(id===source.getId()||p.getProperty('BACKUP_SOURCE_SPREADSHEET_ID')!==source.getId()){throw new Error('備份目的地與來源設定不符');}
  return SpreadsheetApp.openById(id);
}
/** 僅管理者執行的一次性設定，不新增共用、郵件、觸發器或公開權限。 */
function setupBackupArchive(){
  var lock=LockService.getScriptLock();lock.waitLock(10000);
  try{
    var p=PropertiesService.getScriptProperties();
    if(!p.getProperty('BACKUP_SPREADSHEET_ID')){
      var source=getSS_(),book=SpreadsheetApp.create('盤勢有據－資料備份');
      book.setSpreadsheetTimeZone('Asia/Taipei');
      var index=book.getSheets()[0];index.setName('備份目錄');index.getRange(1,1,1,BACKUP_ARCHIVE_HEADER_.length).setValues([BACKUP_ARCHIVE_HEADER_]);
      index.setFrozenRows(1);index.getRange(1,1,1,BACKUP_ARCHIVE_HEADER_.length).setFontWeight('bold').setBackground('#dceee5');index.setColumnWidths(1,BACKUP_ARCHIVE_HEADER_.length,160);
      p.setProperties({BACKUP_SPREADSHEET_ID:book.getId(),BACKUP_SOURCE_SPREADSHEET_ID:source.getId()});
    }
    var archive=backupArchiveBook_();Logger.log('獨立備份試算表：'+archive.getUrl());return {ok:true,url:archive.getUrl()};
  }finally{lock.releaseLock();}
}
function archiveSheetState_(sheet){
  var range=sheet.getDataRange(),v=range.getValues(),f=range.getFormulas(),n=range.getNotes(),formats=range.getNumberFormats(),count=0;
  var inputs=v.map(function(row,i){return row.map(function(x,j){if(f[i][j]){count++;return {formula:f[i][j]};}return x instanceof Date?{date:x.getTime()}:x;});});
  var body=JSON.stringify({inputs:inputs,notes:n,formats:formats,rows:sheet.getMaxRows(),cols:sheet.getMaxColumns(),frozenRows:sheet.getFrozenRows(),frozenCols:sheet.getFrozenColumns(),merges:range.getMergedRanges().map(function(r){return r.getA1Notation();})});
  var hash=Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256,body,Utilities.Charset.UTF_8).map(function(b){return ('0'+(b&255).toString(16)).slice(-2);}).join('');
  var values=JSON.stringify(v);
  return {hash:hash,rows:v.length,cols:v[0].length,formulas:count,values:values,bytes:backupArchiveUtf8Bytes_(values)};
}
function archiveCopyVerified_(sheet,name,kind,opts){
  var source=sheet.getParent(),archive=backupArchiveBook_(),index=archive.getSheetByName('備份目錄');
  if(!index){throw new Error('缺少備份目錄，未更動來源');}
  var before=archiveSheetState_(sheet),key=[source.getId(),String(sheet.getSheetId()),before.hash,kind].join('|');
  var rows=index.getDataRange().getValues(),found=null,indexRow=0;
  if(opts&&opts.sameDay){
    var same=backupArchiveSameDay_(archive,rows,source.getId(),sheet.getSheetId(),kind,before.hash);
    if(same){return {name:sheet.getName(),sheetId:sheet.getSheetId(),archiveSheetId:same.copy.getSheetId(),hash:String(same.row[3]),rows:same.row[7],cols:same.row[8],formulas:same.row[9],indexRow:same.indexRow,reused:true};}
  }
  for(var i=1;i<rows.length;i++){
    if([String(rows[i][0]),String(rows[i][1]),String(rows[i][3]),String(rows[i][10])].join('|')===key){found=rows[i];indexRow=i+1;break;}
  }
  var copy=found?archive.getSheetById(Number(found[4])):null;
  if(!copy){
    // 預檢本次新增量，防止目前未達門檻卻被一份大型快照直接撐爆。
    if(backupArchiveCells_(archive)+sheet.getMaxRows()*sheet.getMaxColumns()>BACKUP_ARCHIVE_ROTATE_CELLS_||backupArchiveBytes_(archive)+before.bytes>BACKUP_ARCHIVE_ROTATE_BYTES_){throw new Error('本次備份將超過分卷門檻，請換新備份檔後重試；來源與舊卷保留');}
    var title=name.slice(0,100);if(archive.getSheetByName(title)){title=name.slice(0,90)+'_'+before.hash.slice(0,8);}
    var orphan=archive.getSheetByName(title);
    if(orphan&&archiveSheetState_(orphan).hash===before.hash){copy=orphan;}
    else{if(orphan){title=name.slice(0,80)+'_'+Utilities.getUuid().slice(0,8);}copy=sheet.copyTo(archive);copy.setName(title);}
    if(sheet.isSheetHidden()){copy.hideSheet();}
    var entry=[source.getId(),String(sheet.getSheetId()),sheet.getName(),before.hash,String(copy.getSheetId()),copy.getName(),nowStamp_(),before.rows,before.cols,before.formulas,kind,'已複製，待核對',before.bytes];
    index.appendRow(entry);indexRow=index.getLastRow();
  }
  SpreadsheetApp.flush();
  var after=archiveSheetState_(copy),current=archiveSheetState_(sheet);
  // 同時比對值，可發現公式複製到另一個活頁簿後失效的情況。
  if(before.hash!==after.hash||before.values!==after.values||current.hash!==before.hash||current.values!==before.values){throw new Error('備份核對不符：'+sheet.getName()+'；原分頁保留');}
  index.getRange(indexRow,12).setValue('核對完成');
  return {name:sheet.getName(),sheetId:sheet.getSheetId(),archiveSheetId:copy.getSheetId(),hash:before.hash,rows:before.rows,cols:before.cols,formulas:before.formulas,indexRow:indexRow};
}
function archiveLiveSheet_(sheet,name,opts){
  var lock=LockService.getScriptLock();if(!lock.tryLock(10000)){throw new Error('備份鎖忙碌，稍後重試');}
  try{return archiveCopyVerified_(sheet,name,'更新前快照',opts);}finally{lock.releaseLock();}
}
/** 大表只備份某一天的列：表頭＋日期欄等於 day 的列，全部存成文字，寫完逐格讀回核對。同一天已有就沿用。 */
function archiveDaySlice_(sheet,column,day,name){
  var lock=LockService.getScriptLock();if(!lock.tryLock(10000)){throw new Error('備份鎖忙碌，稍後重試');}
  try{
    var source=sheet.getParent(),archive=backupArchiveBook_(),index=archive.getSheetByName('備份目錄');
    if(!index){throw new Error('缺少備份目錄，未更動來源');}
    var all=sheet.getDataRange().getValues(),head=all[0],ci=head.indexOf(column);
    if(ci<0){throw new Error('找不到日期欄：'+sheet.getName()+'／'+column+'；未寫入正式資料');}
    var text=function(v){return v&&typeof v.getTime==='function'?Utilities.formatDate(v,'Asia/Taipei','yyyy/MM/dd HH:mm:ss'):String(v);};
    var rows=[head.map(text)];
    for(var i=1;i<all.length;i++){if(backupArchiveDay_(all[i][ci])===day){rows.push(all[i].map(text));}}
    var body=JSON.stringify(rows),kind='當日列快照 '+day;
    var hash=Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256,body,Utilities.Charset.UTF_8).map(function(b){return ('0'+(b&255).toString(16)).slice(-2);}).join('');
    var same=backupArchiveSameDay_(archive,index.getDataRange().getValues(),source.getId(),sheet.getSheetId(),kind,hash);
    if(same){return {name:sheet.getName(),sheetId:sheet.getSheetId(),archiveSheetId:same.copy.getSheetId(),hash:String(same.row[3]),rows:same.row[7],cols:same.row[8],formulas:0,day:day,indexRow:same.indexRow,reused:true};}
    var bytes=backupArchiveUtf8Bytes_(body);
    if(backupArchiveCells_(archive)+rows.length*head.length>BACKUP_ARCHIVE_ROTATE_CELLS_||backupArchiveBytes_(archive)+bytes>BACKUP_ARCHIVE_ROTATE_BYTES_){throw new Error('本次備份將超過分卷門檻，請換新備份檔後重試；來源與舊卷保留');}
    var title=name.slice(0,100);if(archive.getSheetByName(title)){title=name.slice(0,90)+'_'+hash.slice(0,8);}
    var copy=archive.insertSheet(title,archive.getSheets().length);
    if(copy.getMaxRows()>rows.length+1){copy.deleteRows(rows.length+2,copy.getMaxRows()-rows.length-1);}
    if(copy.getMaxColumns()>head.length){copy.deleteColumns(head.length+1,copy.getMaxColumns()-head.length);}
    var range=copy.getRange(1,1,rows.length,head.length);range.setNumberFormat('@');range.setValues(rows);
    index.appendRow([source.getId(),String(sheet.getSheetId()),sheet.getName(),hash,String(copy.getSheetId()),copy.getName(),nowStamp_(),rows.length,head.length,0,kind,'已複製，待核對',bytes]);
    var indexRow=index.getLastRow();
    SpreadsheetApp.flush();
    var back=copy.getRange(1,1,rows.length,head.length).getValues().map(function(r){return r.map(String);});
    if(JSON.stringify(back)!==body){throw new Error('備份核對不符：'+sheet.getName()+'；原分頁保留');}
    index.getRange(indexRow,12).setValue('核對完成');
    return {name:sheet.getName(),sheetId:sheet.getSheetId(),archiveSheetId:copy.getSheetId(),hash:hash,rows:rows.length,cols:head.length,formulas:0,day:day,indexRow:indexRow};
  }finally{lock.releaseLock();}
}
function backupArchiveStatus_(){
  var source=getSS_(),id=PropertiesService.getScriptProperties().getProperty('BACKUP_SPREADSHEET_ID'),pending=source.getSheets().filter(function(s){return isArchiveBackupName_(s.getName());});
  var out={ok:true,configured:!!id,sourceId:source.getId(),pending:pending.map(function(s){return {id:s.getSheetId(),name:s.getName()};}),remaining:pending.length};
  if(id){
    var archive=backupArchiveBook_(),sheets=archive.getSheets();out.archived=Math.max(0,sheets.length-1);
    // 2026/11/12 管理者「保留 7 天、自動清理」：回報大小（試算表上限 1,000 萬格）與可清理的份數，只讀。
    out.cells=sheets.reduce(function(n,s){return n+s.getMaxRows()*s.getMaxColumns();},0);
    out.cellLimit=10000000;
    // 2026/12/09：Google 另有 100MB 內容上限；到 60MB 或 950 萬格就自動新增備份檔接手
    out.bytes=backupArchiveBytes_(archive);out.byteLimit=100000000;out.rotateBytes=BACKUP_ARCHIVE_ROTATE_BYTES_;out.rotateCells=BACKUP_ARCHIVE_ROTATE_CELLS_;
    var plan=backupArchivePrunePlan_(archive,7);out.prunable=plan.drop.length;out.prunableCells=plan.cells;out.oldest=plan.oldest;
  }
  return out;
}
/* 2026/11/12 管理者：雲端每天的備份越積越多，「保留 7 天、自動清理」。
   純規則：核對時間早於 days 天的備份分頁才清；每個來源分頁（來源試算表＋原分頁名稱去掉時間戳）永遠留最新一份，
   確保隨時有一個還原點；目錄列不刪，狀態改成「已清理 日期」留紀錄。 */
function backupArchiveAge_(value){
  if(value&&typeof value.getTime==='function'){return value.getTime();}
  var m=String(value||'').match(/(\d{4})\/(\d{1,2})\/(\d{1,2})(?:\s+(\d{1,2}):(\d{2}))?/);
  return m?new Date(+m[1],+m[2]-1,+m[3],+(m[4]||0),+(m[5]||0)).getTime():0;
}
function backupArchiveTabKey_(row){
  return String(row[0])+'|'+String(row[2]).replace(/^(?:備份_|持股備份_|影片整併備份-)\d{4}_\d{6}_/,'').replace(/^(?:備份_|持股備份_|影片整併備份-)/,'');
}
function backupArchivePrunePlan_(archive,days){
  var index=archive.getSheetByName('備份目錄');if(!index){throw new Error('缺少備份目錄');}
  var rows=index.getDataRange().getValues(),cutoff=Date.now()-days*86400000,latest={},drop=[],cells=0,oldest=0;
  for(var i=1;i<rows.length;i++){
    if(/^已清理/.test(String(rows[i][11]))){continue;}
    var at=backupArchiveAge_(rows[i][6]),key=backupArchiveTabKey_(rows[i]);
    if(at&&(!oldest||at<oldest)){oldest=at;}
    if(!latest[key]||at>latest[key].at){latest[key]={at:at,row:i};}
  }
  for(var j=1;j<rows.length;j++){
    if(/^已清理/.test(String(rows[j][11]))){continue;}
    var t=backupArchiveAge_(rows[j][6]),k=backupArchiveTabKey_(rows[j]);
    if(!t||t>=cutoff||latest[k].row===j){continue;}
    var sheet=archive.getSheetById(Number(rows[j][4]));
    if(sheet&&sheet.getName()!=='備份目錄'){cells+=sheet.getMaxRows()*sheet.getMaxColumns();}
    drop.push({row:j+1,sheetId:Number(rows[j][4]),name:String(rows[j][5]),at:Utilities.formatDate(new Date(t),'Asia/Taipei','yyyy/MM/dd HH:mm'),exists:!!sheet});
  }
  return {drop:drop,cells:cells,oldest:oldest?Utilities.formatDate(new Date(oldest),'Asia/Taipei','yyyy/MM/dd'):''};
}
function backupArchivePrune_(days,dry){
  days=Math.max(7,Number(days)||7);
  var lock=LockService.getScriptLock();if(!lock.tryLock(10000)){throw new Error('備份鎖忙碌，稍後重試');}
  try{
    var archive=backupArchiveBook_(),index=archive.getSheetByName('備份目錄'),plan=backupArchivePrunePlan_(archive,days),done=[],started=Date.now();
    if(!dry){
      var stamp=Utilities.formatDate(new Date(),'Asia/Taipei','yyyy/MM/dd');
      for(var i=0;i<plan.drop.length&&Date.now()-started<200000;i++){
        var d=plan.drop[i],sheet=d.exists?archive.getSheetById(d.sheetId):null;
        if(sheet&&sheet.getName()!=='備份目錄'){archive.deleteSheet(sheet);}
        index.getRange(d.row,12).setValue('已清理 '+stamp+'（保留 '+days+' 天）');done.push(d.name);
      }
    }
    var status=backupArchiveStatus_();status.days=days;status.dry=!!dry;status.plan=plan.drop.slice(0,60);status.pruned=done.length;
    status.left=plan.drop.length-done.length;return status;
  }finally{lock.releaseLock();}
}
function migrateBackupArchive_(){
  var lock=LockService.getScriptLock();if(!lock.tryLock(10000)){throw new Error('備份鎖忙碌，稍後重試');}
  try{
    var source=getSS_(),archive=backupArchiveBook_(),started=Date.now(),verified=[],errors=[];
    var pending=source.getSheets().filter(function(s){return isArchiveBackupName_(s.getName());});
    // 使用中的工作表仍引用某備份時，不得移除該備份。
    var formulas=source.getSheets().filter(function(s){return !isArchiveBackupName_(s.getName());}).map(function(s){return JSON.stringify(s.getDataRange().getFormulas());}).join('\n');
    var named=source.getNamedRanges().map(function(r){return r.getRange().getSheet().getSheetId();});
    for(var i=0;i<pending.length&&Date.now()-started<120000&&verified.length<12;i++){
      var sheet=pending[i];
      try{
        if(formulas.indexOf(sheet.getName())>=0||named.indexOf(sheet.getSheetId())>=0){throw new Error('正式公式／命名範圍仍引用此备份，先保留');}
        var result=archiveCopyVerified_(sheet,sheet.getName(),'移出主檔');
        source.deleteSheet(sheet);
        archive.getSheetByName('備份目錄').getRange(result.indexRow,12).setValue('核對完成，已移出主檔');verified.push(result);
      }catch(e){errors.push({name:sheet.getName(),error:String(e.message||e).slice(0,180)});}
    }
    var status=backupArchiveStatus_();status.verified=verified;status.errors=errors;status.done=status.remaining===0;return status;
  }finally{lock.releaseLock();}
}
/* 2026/11/18 管理者：備份檔超過試算表 1,000 萬格上限後，Google 把它設成永久唯讀（連刪分頁都存不了），所有修正都停在備份。
   專案的指令碼屬性超過 50 個，編輯器介面改不了，所以由程式換新檔：建立新的「盤勢有據－資料備份」（同樣的備份目錄表頭），
   新 ID 寫進 BACKUP_SPREADSHEET_ID，舊 ID 依序記在 BACKUP_SPREADSHEET_HISTORY（舊檔保留可讀，不刪）。
   快照前若目前的檔已達 950 萬格就自動換新，不再讓上限擋住修正。 */
var BACKUP_ARCHIVE_ROTATE_CELLS_=9500000;
function backupArchiveCells_(archive){
  return archive.getSheets().reduce(function(n,s){return n+s.getMaxRows()*s.getMaxColumns();},0);
}
function backupArchiveRotate_(force,incomingCells,incomingBytes,reason){
  var lock=LockService.getScriptLock();if(!lock.tryLock(10000)){throw new Error('備份鎖忙碌，稍後重試');}
  try{
    var p=PropertiesService.getScriptProperties(),source=getSS_(),old=p.getProperty('BACKUP_SPREADSHEET_ID')||'';
    if(old&&!force){
      var cells=0,bytes=0;
      try{var current=SpreadsheetApp.openById(old);cells=backupArchiveCells_(current);bytes=backupArchiveBytes_(current);}catch(e){cells=BACKUP_ARCHIVE_ROTATE_CELLS_;}
      if(cells+(Number(incomingCells)||0)<BACKUP_ARCHIVE_ROTATE_CELLS_&&bytes+(Number(incomingBytes)||0)<BACKUP_ARCHIVE_ROTATE_BYTES_){return {ok:true,rotated:false,cells:cells,bytes:bytes};}
      reason=reason||('接近上限：'+cells+' 格、'+Math.round(bytes/1e6)+'MB');
    }
    var book=SpreadsheetApp.create('盤勢有據－資料備份');
    book.setSpreadsheetTimeZone('Asia/Taipei');
    var index=book.getSheets()[0];index.setName('備份目錄');index.getRange(1,1,1,BACKUP_ARCHIVE_HEADER_.length).setValues([BACKUP_ARCHIVE_HEADER_]);
    index.setFrozenRows(1);index.getRange(1,1,1,BACKUP_ARCHIVE_HEADER_.length).setFontWeight('bold').setBackground('#dceee5');index.setColumnWidths(1,BACKUP_ARCHIVE_HEADER_.length,160);
    var history=(p.getProperty('BACKUP_SPREADSHEET_HISTORY')||'').split(',').filter(String);
    if(old&&history.indexOf(old)<0){history.push(old);}
    p.setProperties({BACKUP_SPREADSHEET_ID:book.getId(),BACKUP_SOURCE_SPREADSHEET_ID:source.getId(),BACKUP_SPREADSHEET_HISTORY:history.join(',')});
    reason=reason||'管理者手動換新';
    backupArchiveRotateNotice_(book,history.length,reason);
    return {ok:true,rotated:true,previous:old,history:history.length,url:book.getUrl(),reason:reason};
  }finally{lock.releaseLock();}
}
/** 換新備份檔後通知管理者，寫明新檔怎麼接上（都已自動完成）。通知失敗不影響備份。 */
function backupArchiveRotateNotice_(book,previousCount,reason){
  if(typeof notifyAdmin_!=='function'){return;}
  notifyAdmin_('獨立備份檔已自動換新',
    '原因：'+reason+'\n新備份檔：'+book.getUrl()+'\n\n'+
    '怎麼接上（已自動完成，不用手動設定）：\n'+
    '・Apps Script：指令碼屬性 BACKUP_SPREADSHEET_ID 已改成新檔。\n'+
    '・GitHub：所有套用都經由 Apps Script 的 backup-archive 備份，不用改 Secrets 或工作流程。\n'+
    '・舊備份檔保留在雲端硬碟、不刪不改（共 '+previousCount+' 個舊檔，ID 記在指令碼屬性 BACKUP_SPREADSHEET_HISTORY），仍可開啟查舊備份。');
}
function backupArchiveRequest_(key,op,namesJson,expectedSource){
  var expected=PropertiesService.getScriptProperties().getProperty('ADMIN_KEY');
  if(!expected||String(key)!==expected){throw new Error('未授權');}
  // 2026/11/25 主資料分卷：GitHub 的 SPREADSHEET_ID 換卷後會是舊卷，分卷動作另外核對來源（Mainvolume.gs）
  if(/^main-/.test(op)){return mainVolumeRequest_(op,JSON.parse(namesJson||'{}'),expectedSource);}
  // 換卷後 GitHub 的 SPREADSHEET_ID 是舊卷：來源是使用中或任一舊卷都算同一個專案，備份一律備份使用中的一卷
  if(expectedSource&&expectedSource!==getSS_().getId()&&mainVolumeState_().chain.map(function(v){return v.id;}).indexOf(expectedSource)<0){throw new Error('備份來源試算表與請求不符');}
  if(op==='status'){return backupArchiveStatus_();}
  if(/^history-(?:status|reserve|commit|route)$/.test(op)){
    return historyArchiveRequest_(op, JSON.parse(namesJson || '{}'));
  }
  if(op==='migrate'){return migrateBackupArchive_();}
  // 2026/11/12：prune-preview 只列會清哪些；prune 才真的刪（保留 7 天，每個分頁至少留最新一份）。
  if(op==='prune-preview'){return backupArchivePrune_(7,true);}
  if(op==='prune'){return backupArchivePrune_(7,false);}
  // 2026/11/18：rotate 換新備份檔（舊檔保留）；snapshot 前到 950 萬格也自動換新
  if(op==='rotate'){var r=backupArchiveRotate_(true),st=backupArchiveStatus_();st.rotate=r;return st;}
  // 2026/12/09：每天的容量檢查——接近 950 萬格或 60MB 就新增備份檔接手；沒到就不動（不清理任何備份）
  if(op==='maintain'){var m=backupArchiveRotate_(false,0,0,''),ms=backupArchiveStatus_();ms.rotate=m;return ms;}
  if(op!=='snapshot'){throw new Error('不支援的備份操作');}
  var names=JSON.parse(namesJson),source=getSS_();
  var allowed=['操作紀錄','會員持股','每日推播內容','逐字稿判讀稽核','持股追蹤','影片清單','會員簡訊'];
  // 名稱可以是字串，或 {name, day}；大表一定要帶日期（只備份那一天的列）
  var items=(Array.isArray(names)?names:[]).map(function(n){return typeof n==='string'?{name:n,day:''}:{name:String((n&&n.name)||''),day:backupArchiveDay_(n&&n.day)};});
  var list=items.map(function(x){return x.name;});
  if(!items.length||items.length>5||list.some(function(n){return allowed.indexOf(n)<0;})||list.some(function(n,i){return list.indexOf(n)!==i;})){throw new Error('備份分頁不在允許範圍');}
  items.forEach(function(x){if(BACKUP_ARCHIVE_DAY_TABLES_[x.name]&&!x.day){throw new Error('「'+x.name+'」只備份要改的那一天，請帶日期；未寫入正式資料');}});
  var rotations=[],first=backupArchiveRotate_(false,0,0,'');if(first.rotated){rotations.push(first);}
  var stamp=Utilities.formatDate(new Date(),'Asia/Taipei','MMdd_HHmmss'),out=[];
  items.forEach(function(x){
    var sheet=source.getSheetByName(x.name);if(!sheet){throw new Error('來源分頁不存在：'+x.name);}
    var column=BACKUP_ARCHIVE_DAY_TABLES_[x.name];
    var once=function(){
      if(column){return archiveDaySlice_(sheet,column,x.day,'備份_'+stamp+'_'+x.name+'_'+x.day.replace(/\//g,''));}
      var incoming=sheet.getMaxRows()*sheet.getMaxColumns();if(incoming>=BACKUP_ARCHIVE_ROTATE_CELLS_){throw new Error('單份備份過大，需分片，來源保留');}
      var r=backupArchiveRotate_(false,incoming,0,'');if(r.rotated){rotations.push(r);}
      return archiveLiveSheet_(sheet,'備份_'+stamp+'_'+x.name,{sameDay:true});
    };
    try{out.push(once());}
    catch(e){
      // Google 回報檔案太大（或預檢會超過門檻）：換新備份檔，在新檔重做同一份；新檔還是失敗就照常回報錯誤
      var message=String((e&&e.message)||e);
      if(!BACKUP_ARCHIVE_FULL_.test(message)){throw e;}
      rotations.push(backupArchiveRotate_(true,0,0,'備份時 Google 回報：'+message.slice(0,120)));
      out.push(once());
    }
  });
  return {ok:true,sourceId:source.getId(),verified:out,rotations:rotations};
}

/** 獨立歷史封存目錄。舊卷只封存，不刪分頁；主資料表不存歷史 payload。 */
var HISTORY_ARCHIVE_HEAD_ = ['資料集','卷號','試算表ID','狀態','來源指紋','配置格數','文字bytes','更新時間'];
var HISTORY_ARCHIVE_CELL_BUDGET_ = 2000000;
var HISTORY_ARCHIVE_BYTE_BUDGET_ = 20000000;
function historyArchiveDirectory_(create) {
  var p=PropertiesService.getScriptProperties(), id=p.getProperty('HISTORY_ARCHIVE_DIRECTORY_ID');
  if(id){return SpreadsheetApp.openById(id);}
  if(!create){return null;}
  var folder=DriveApp.createFolder('盤勢有據－歷史封存');
  var book=SpreadsheetApp.create('盤勢有據－歷史封存目錄');
  DriveApp.getFileById(book.getId()).moveTo(folder);
  book.setSpreadsheetTimeZone('Asia/Taipei');
  var sh=book.getSheets()[0];sh.setName('分卷目錄');
  sh.getRange(1,1,1,HISTORY_ARCHIVE_HEAD_.length).setValues([HISTORY_ARCHIVE_HEAD_]);sh.setFrozenRows(1);
  p.setProperties({HISTORY_ARCHIVE_DIRECTORY_ID:book.getId(),HISTORY_ARCHIVE_FOLDER_ID:folder.getId()});
  return book;
}
function historyArchiveRequest_(op, opts) {
  opts=opts||{};
  var lock=LockService.getScriptLock();if(!lock.tryLock(10000)){throw new Error('封存目錄忙碌，稍後重試');}
  try {
    var book=historyArchiveDirectory_(op==='history-reserve');
    if(!book){return {ok:true,configured:false,volumes:[]};}
    var sh=book.getSheetByName('分卷目錄'), rows=sh.getDataRange().getValues();
    if(op==='history-status'){
      return {ok:true,configured:true,volumes:rows.slice(1).map(function(r){return {dataset:r[0],volume:r[1],bookId:r[2],state:r[3],sha:r[4],cells:r[5],bytes:r[6]};})};
    }
    var dataset=String(opts.dataset||'');
    if(!/^[a-z][a-z0-9-]{0,60}$/.test(dataset)){throw new Error('封存資料集名稱不合法');}
    if(op==='history-route'){
      for(var j=rows.length-1;j>=1;j--){if(rows[j][0]===dataset&&rows[j][3]==='已核對'){return {ok:true,found:true,dataset:dataset,bookId:rows[j][2],volume:rows[j][1],sha:rows[j][4]};}}
      return {ok:true,found:false};
    }
    if(op==='history-commit') {
      var i=Number(opts.row), r=rows[i-1];
      if(!r||r[0]!==dataset||String(r[2])!==String(opts.bookId)||r[3]!=='準備中'){throw new Error('封存提交來源不符');}
      if(!/^[a-f0-9]{64}$/.test(String(opts.sha||''))){throw new Error('缺少讀回指紋');}
      // 指紋在 Python 完整讀回後送入；目錄只公開已驗證版本。
      var volume=SpreadsheetApp.openById(r[2]), cells=backupArchiveCells_(volume);
      if(cells>HISTORY_ARCHIVE_CELL_BUDGET_||Number(opts.bytes)>HISTORY_ARCHIVE_BYTE_BUDGET_){throw new Error('封存卷超過保守容量門檻，舊卷保留');}
      sh.getRange(i,4,1,5).setValues([['已核對',opts.sha,cells,Number(opts.bytes)||0,nowStamp_()]]);
      return {ok:true,verified:true,volume:r[1],cells:cells};
    }
    var cells=Number(opts.cells), bytes=Number(opts.bytes), email=String(opts.serviceEmail||'');
    if(!(cells>0&&cells<=HISTORY_ARCHIVE_CELL_BUDGET_)||!(bytes>0&&bytes<=HISTORY_ARCHIVE_BYTE_BUDGET_)){throw new Error('單卷資料過大，請按年份或代號分片');}
    if(!/^[^@]+@[^@]+\.iam\.gserviceaccount\.com$/.test(email)){throw new Error('封存僅能沿用既有服務帳號');}
    var allowed=getSS_().getEditors().some(function(u){return u.getEmail()===email;});
    if(!allowed){throw new Error('服務帳號不是主表既有編輯者');}
    if(!/^[a-f0-9]{64}$/.test(String(opts.sha||''))){throw new Error('缺少來源指紋');}
    var match=-1;
    for(var n=1;n<rows.length;n++){if(rows[n][0]===dataset&&rows[n][4]===opts.sha&&/^(已核對|準備中)$/.test(rows[n][3])){match=n;break;}}
    if(match>=0){var found=rows[match];return {ok:true,unchanged:found[3]==='已核對',bookId:found[2],volume:found[1],row:match+1};}
    var number=rows.length, volume=SpreadsheetApp.create('盤勢有據－歷史封存 '+number+' '+dataset);
    volume.setSpreadsheetTimeZone('Asia/Taipei');
    DriveApp.getFileById(volume.getId()).moveTo(DriveApp.getFolderById(PropertiesService.getScriptProperties().getProperty('HISTORY_ARCHIVE_FOLDER_ID')));
    volume.addEditor(email);
    sh.appendRow([dataset,number,volume.getId(),'準備中',opts.sha,cells,bytes,nowStamp_()]);
    return {ok:true,unchanged:false,bookId:volume.getId(),volume:number,row:sh.getLastRow()};
  } finally {lock.releaseLock();}
}
