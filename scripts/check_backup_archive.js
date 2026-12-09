// 使用假試算表服務驗證真實封存函式；失敗時不得移除來源。
const fs=require('fs'),vm=require('vm'),crypto=require('crypto'),assert=require('assert');
let next=1,corrupt=false,tooLarge=0,notices=[],props={},books={},main;
class Range{
 constructor(s,r=1,c=1,n=s.values.length,m=s.values[0].length){Object.assign(this,{s,r,c,n,m});}
 grid(k,empty=''){const a=this.s[k]||[];return Array.from({length:this.n},(_,i)=>Array.from({length:this.m},(_,j)=>a[this.r+i-1]?.[this.c+j-1]??empty));}
 getValues(){return this.grid('values');}getValue(){return this.grid('values')[0][0];}setNumberFormat(){return this;}getFormulas(){return this.grid('formulas');}getNotes(){return this.grid('notes');}getNumberFormats(){return this.grid('formats','General');}getMergedRanges(){return[];}
 setValues(v){for(let i=0;i<v.length;i++){this.s.values[this.r+i-1]??=[];for(let j=0;j<v[i].length;j++)this.s.values[this.r+i-1][this.c+j-1]=v[i][j];}return this;}
 setValue(v){return this.setValues([[v]]);}setFontWeight(){return this;}setBackground(){return this;}
}
class Sheet{
 constructor(book,name,v=[['h'],['x']]){Object.assign(this,{book,name,values:v,id:next++,fr:0,fc:0,hidden:false});book.sheets.push(this);}
 getName(){return this.name;}setName(n){if(this.book.getSheetByName(n))throw Error('duplicate');this.name=n;return this;}getSheetId(){return this.id;}getParent(){return this.book;}getDataRange(){return new Range(this);}getRange(r,c,n=1,m=1){return new Range(this,r,c,n,m);}deleteRows(){}deleteColumns(){}getMaxRows(){return 100;}getMaxColumns(){return 15;}getFrozenRows(){return this.fr;}getFrozenColumns(){return this.fc;}setFrozenRows(n){this.fr=n;}isSheetHidden(){return this.hidden;}hideSheet(){this.hidden=true;}
 setColumnWidths(){}getLastRow(){return this.values.length;}appendRow(v){this.values.push(v);}
 copyTo(book){if(tooLarge){tooLarge--;throw Error("Couldn't save document with id x: Document is too large.");}let x=new Sheet(book,'copy'+next,structuredClone(this.values));for(const k of ['formulas','notes','formats','fr','fc','hidden'])x[k]=structuredClone(this[k]);if(corrupt)x.values[1][0]='BROKEN';return x;}
}
class Book{
 constructor(id){this.id=id;this.sheets=[];books[id]=this;new Sheet(this,'Sheet1');}
 getId(){return this.id;}getUrl(){return 'https://docs.google.com/spreadsheets/d/'+this.id+'/edit';}getSheets(){return [...this.sheets];}getSheetByName(n){return this.sheets.find(s=>s.name===n);}getSheetById(n){return this.sheets.find(s=>s.id===n);}deleteSheet(s){this.sheets=this.sheets.filter(x=>x!==s);}getNamedRanges(){return [];}insertSheet(n){return new Sheet(this,n,[['']]);}setSpreadsheetTimeZone(){}
}
const property={getProperty:k=>props[k],setProperties:v=>Object.assign(props,v)};
const ctx={console,Logger:{log(){}},PropertiesService:{getScriptProperties:()=>property},LockService:{getScriptLock:()=>({waitLock(){},tryLock(){return true;},releaseLock(){}})},SpreadsheetApp:{create:()=>new Book(books.archive?'archive'+(next++):'archive'),openById:id=>books[id],flush(){}},getSS_:()=>main,notifyAdmin_:(subject,body)=>notices.push(subject+' '+body),nowStamp_:()=> '2026/10/14 15:00:00',Utilities:{DigestAlgorithm:{SHA_256:'sha256'},Charset:{UTF_8:'utf8'},computeDigest:(_,b)=>Array.from(crypto.createHash('sha256').update(b).digest()),formatDate:()=> '1014_150000',getUuid:()=>crypto.randomUUID()}};
vm.createContext(ctx);vm.runInContext(fs.readFileSync('public-site/gas-source/Backuparchive.gs','utf8'),ctx);
function reset(){props={ADMIN_KEY:'test'};books={};main=new Book('main');main.getSheets()[0].setName('操作紀錄');ctx.setupBackupArchive();}
reset();let a=new Sheet(main,'備份_1011_105920_每日推播內容',[['日期','內容'],['2026/10/11','原文']]);a.notes=[['來源',''],['註記','']];a.formats=[['General','General'],['yyyy/mm/dd','General']];a.fr=1;
let result=ctx.backupArchiveRequest_('test','migrate','[]');assert(result.done);assert(!main.getSheetByName(a.name));assert.equal(books.archive.getSheetByName(a.name).values[1][1],'原文');assert.equal(result.verified.length,1);
assert(ctx.backupArchiveRequest_('test','migrate','[]').done);assert.equal(books.archive.getSheets().length,2);
reset();a=new Sheet(main,'備份_error');corrupt=true;result=ctx.migrateBackupArchive_();assert.equal(result.remaining,1);assert.equal(result.errors.length,1);assert(main.getSheetByName(a.name));corrupt=false;
reset();a=new Sheet(main,'備份_referenced');main.getSheets()[0].formulas=[["='備份_referenced'!A1"],['']];result=ctx.migrateBackupArchive_();assert.equal(result.remaining,1);assert(main.getSheetByName(a.name));
reset();result=ctx.backupArchiveRequest_('test','snapshot','["操作紀錄"]');assert.equal(result.verified.length,1);let count=books.archive.getSheets().length;ctx.backupArchiveRequest_('test','snapshot','["操作紀錄"]');assert.equal(books.archive.getSheets().length,count);assert(main.getSheetByName('操作紀錄'));
assert.throws(()=>ctx.backupArchiveRequest_('wrong','migrate','[]'),/未授權/);assert.throws(()=>ctx.backupArchiveRequest_('test','snapshot','["寄送帳本"]'),/範圍/);props.BACKUP_SPREADSHEET_ID='main';assert.throws(()=>ctx.backupArchiveBook_(),/設定不符/);
assert(!ctx.isArchiveBackupName_('每日推播內容'));assert(ctx.isArchiveBackupName_('持股備份_1014_v178'));assert(ctx.isArchiveBackupName_('影片整併備份-20261014'));
// 2026/12/09：同一天同一張表只留第一份
reset();let first=ctx.backupArchiveRequest_('test','snapshot','["操作紀錄"]');main.getSheetByName('操作紀錄').values.push(['新列']);
let again=ctx.backupArchiveRequest_('test','snapshot','["操作紀錄"]');assert(again.verified[0].reused);assert.equal(again.verified[0].archiveSheetId,first.verified[0].archiveSheetId);
// 大表只備份要改的那一天的列；沒帶日期就停下
reset();let big=new Sheet(main,'逐字稿判讀稽核',[['來源影片ID','影片日期','判讀JSON'],['a','2026/12/08','{"x":1}'],['b','2026-12-09','{"y":2}'],['c','2026/12/9','00123']]);
assert.throws(()=>ctx.backupArchiveRequest_('test','snapshot','["逐字稿判讀稽核"]'),/帶日期/);
let slice=ctx.backupArchiveRequest_('test','snapshot',JSON.stringify([{name:'逐字稿判讀稽核',day:'2026/12/09'},'每日推播內容'].slice(0,1)));
let sliced=books.archive.getSheetById(slice.verified[0].archiveSheetId);assert.deepEqual(sliced.values,[['來源影片ID','影片日期','判讀JSON'],['b','2026-12-09','{"y":2}'],['c','2026/12/9','00123']]);
assert(Number(books.archive.getSheetByName('備份目錄').values.at(-1)[12])>0);
assert(ctx.backupArchiveRequest_('test','snapshot',JSON.stringify([{name:'逐字稿判讀稽核',day:'2026/12/09'}])).verified[0].reused);
// Google 回報檔案太大：當場換新備份檔、在新檔重做同一份，並通知管理者怎麼接上
reset();notices=[];tooLarge=1;let rotated=ctx.backupArchiveRequest_('test','snapshot','["操作紀錄"]');
assert.equal(rotated.verified.length,1);assert.equal(rotated.rotations.length,1);assert.notEqual(props.BACKUP_SPREADSHEET_ID,'archive');
assert.equal(props.BACKUP_SPREADSHEET_HISTORY,'archive');assert(books.archive);assert.equal(notices.length,1);assert(/BACKUP_SPREADSHEET_ID/.test(notices[0])&&/GitHub/.test(notices[0]));
// 每日容量檢查：沒到門檻不動；內容量接近 60MB 就新增備份檔
reset();notices=[];let kept=ctx.backupArchiveRequest_('test','maintain','[]');assert(!kept.rotate.rotated);assert.equal(props.BACKUP_SPREADSHEET_ID,'archive');assert.equal(notices.length,0);
ctx.backupArchiveRequest_('test','snapshot','["操作紀錄"]');vm.runInContext('BACKUP_ARCHIVE_ROTATE_BYTES_=10',ctx);
let moved=ctx.backupArchiveRequest_('test','maintain','[]');assert(moved.rotate.rotated);assert(/接近上限/.test(moved.rotate.reason));assert.equal(notices.length,1);assert.equal(books.archive.getSheets().length,2);
vm.runInContext('BACKUP_ARCHIVE_ROTATE_BYTES_=60000000',ctx);
console.log('12/09 same-day reuse, day slice for big tables, too-large rotate+retry+notice, daily maintain passed');
console.log('backup copy/verify/migrate, failed copy preserved, references preserved, idempotence, main destination rejection and auth passed');
