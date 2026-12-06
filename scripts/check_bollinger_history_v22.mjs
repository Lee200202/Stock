// 離線核對既有逐日資料；資料目錄由參數提供，不抓取或寫入正式資料。
import fs from 'node:fs';
import vm from 'node:vm';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import {execFileSync} from 'node:child_process';
import assert from 'node:assert/strict';
const dir = process.argv[2];
if (!dir) throw new Error('請指定既有 bt 資料目錄');
const {loadAll} = await import(pathToFileURL(path.join(dir,'load.mjs')));
const all = loadAll(dir);
const extract = s => s.slice(s.indexOf('/* BB-CORE-BEGIN */'),s.indexOf('/* BB-CORE-END */'));
const make = s => { const c={}; vm.createContext(c); vm.runInContext(extract(s),c); return c; };
const old = make(execFileSync('git',['show','f322dbfa9:public-site/gas-source/Bollinger.gs'],{encoding:'utf8'}));
const now = make(fs.readFileSync('public-site/gas-source/Bollinger.gs','utf8'));
const periods = {T:['2026-05-01','2026-11-30'],H1:['2025-05-01','2026-04-30'],H2:['2017-03-01','2025-04-30']};
const out=Object.fromEntries(Object.keys(periods).map(k=>[k,{days:0,ride:0,crash:0,examples:{}}]));
let shapes=0, changes=0;
for(const [code,bars] of Object.entries(all)) {
  if(code==='TWII') continue;
  for(let i=30;i<bars.length;i++) {
    const day=bars[i].date, pn=Object.keys(periods).find(k=>day>=periods[k][0]&&day<=periods[k][1]);
    if(!pn) continue;
    const window=bars.slice(Math.max(0,i-149),i+1), a=old.bbEvaluate_(window), b=now.bbEvaluate_(window);
    assert.equal(b.key,a.key,`${code} ${day} 形態改變`); shapes++;
    const ride=b.key==='all_up'&&b.pctB>=.8&&b.slopes.mid>.015&&1+b.bwChg>=1;
    const crash=b.key==='open_down'&&b.bw>=.30&&b.pctB<=.05;
    const expected=ride?'上軌分批減倉（強勢沿軌，留底倉設移動停利）':crash?'急殺末端超賣，提防反抽（勿追空）':a.action;
    assert.equal(b.action,expected,`${code} ${day} 動作不符`);
    const r=out[pn]; r.days++;
    if(ride||crash) { const k=ride?'ride':'crash';r[k]++;changes++;r.examples[k]??={code,day,action:b.action,pctB:b.pctB,mid:b.slopes.mid,bw:b.bw,bwRatio:1+b.bwChg}; }
  }
}
console.log(JSON.stringify({shapes,shapeChanges:0,actionChanges:changes,periods:out},null,2));
