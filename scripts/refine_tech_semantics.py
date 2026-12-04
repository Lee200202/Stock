"""Stage two: semantic diagrams, unique visuals and traceable chapter evidence.

Run after refine_tech_reader.py. Evidence extracts are source rules, not invented
production screenshots or claims about a successful model run.
"""
from pathlib import Path
from bs4 import BeautifulSoup
from html import escape as e
import json,re,hashlib
R=Path(__file__).resolve().parents[1]; B=R/'public-site/gas-source'; A=R/'public-site/assets/tech-book'
TYPES={1:'transit',2:'transit',3:'layers',4:'branch',5:'inline',6:'layers',7:'branch',8:'lanes',9:'branch',10:'inline',11:'lanes',12:'inline',13:'branch',14:'transit',15:'inline',16:'branch',17:'inline',18:'transit',19:'transit',20:'lanes',21:'transit',22:'loop',23:'loop',24:'layers',25:'lanes'}
SELECT={1:[0,2,4,6],2:[0,2,3,5,7],3:[0,1,4],4:[0,1,5,6],5:[0,1,2,4,5],6:[0,2,3,4,5],7:[0,1,2,5],8:[1,2,3,4,5,6],9:[0,2,3,4,5,7],10:[0,1,2,3,5],11:[0,2,4,5,6,7],12:[0,2,4,5,6],13:[0,2,3,4,5,6],14:[0,1,4,7],15:[1,2,3,4,5],16:[0,2,6,7],17:[0,2,3,4,5],18:[0,2,4,7],19:[0,4,5,7],20:[1,2,3,4,5,6],21:[0,2,3,5,6],22:[0,1,3,4,5],23:[0,4,6,7],24:[0,3,4],25:[0,2,3,4,5,6,7]}
NAMES={'transit':'進度路徑','branch':'條件分支','inline':'原句標註','lanes':'對照泳道','layers':'結構分層','loop':'有界接續'}
BRANCH={
4:[('檢查資料狀態','先確認查詢範圍、資料時間與來源。','知道這一份資料是否仍有效。'),('有效：讀取快取','有效期間內使用對應的已存結果。','快取的日期與查詢範圍一致。'),('過期：回源核對','快取過期後重新核對來源與資料時間。','新資料和核對時間一起更新。'),('失敗：標示缺值','來源不可用時顯示延遲或缺值，不冒充即時。','畫面仍說明當前限制與時間。')],
7:[('先檢查工具權限','模型回答與程式工具的權限分開。','每個動作都有明確的授權範圍。'),('可讀：公開查詢','公開助理可以整理授權的公開資料。','回覆不包含訂閱名單或私人原文。'),('不可寫：拒絕修改','公開助理不能修改正式紀錄或代替管理者操作。','請求沒有觸發寫入或寄送。'),('需寫：程式守門','正式修改走管理者與程式既有流程。','資料通過驗證才由程式寫入。')],
16:[('主張有本股依據？','先看原句真的談哪一檔與哪個主張。','公司、日期與原句可以互相核對。'),('是：核對主張','核對本股事實、時間與數字的歸屬。','每項公開主張都有可回查依據。'),('否：不補結論','只有名稱或條件不足，不補成投資看法。','沒有硬湊來源未說的結論。'),('衝突：先待核','來源矛盾或跨股挪用時保留衝突。','可發布項與待核項分開。')]}
EXAMPLES={5:'示意範例：把原句、問題與工具結果一起交給模型；整理結論仍要回查原稿。',10:'示意範例：台積電 2330，價位 172 元，成交 20 張。代號、價位、數量不能互換。',12:'示意範例：外資賣出／觀眾問能否賣／講者說今天賣。三句的動作主體不同。',15:'示意範例：原稿只說「營收增加」；不能改寫成「因此股價一定上漲」。',17:'示意範例：過去買過／如果跌到才買／今天買進。回顧、條件與當日動作分開。'}
PHOTO={2:'stage01-transcript-seal.webp',3:'stage03-entity-loupe.webp',4:'ch04-cache-drawer.webp',5:'ch05-overlap-ribbons.webp',6:'ch06-context-measures.webp',7:'ch07-permission-lock.webp',8:'ch08-blind-compare.webp',10:'stock-2308-kline-20261203.webp',11:'ch11-anonymous-dossier.webp',12:'ch12-subject-nameplates.webp',13:'stage04-dual-tray-sort.webp',14:'ch14-source-strips.webp',15:'stage05-five-stamps-desk.webp',16:'ch16-claim-sieve.webp',18:'pages-release-20261203.webp',20:'ch20-fingerprint-scrolls.webp',22:'ch22-recovery-toggle.webp',25:'screen-identify-frame.webp'}
# Each excerpt is selected from real public source. Missing matches fail the build.
PROOF={
1:('public-site/gas-source/TechCaseStudies.html','立即電','誤字查詢必須有已知對照，不能把一般詞硬配成股票。'),
2:('public-site/gas-source/Tech.html','tech-overview','文章、行情與績效有各自的資料處理階段；單一成功訊息不能代替全部讀回。'),
3:('public-site/gas-source/TechReader.html','loading','本章照片延後載入；這不代表主站所有資料都已做靜態分片。'),
4:('site-api/worker.mjs','cache','快取有自己的讀取路徑；Pages 的部署狀態不能證明資料已更新。'),
5:('pipeline/pipeline.py','CHUNK_SIZE =','原稿分塊大小由程式定義；此參數不能證明每次請求都有重疊視窗。'),
6:('pipeline/pipeline.py','CHUNK_SIZE =','切塊字數與模型上下文上限是不同概念；這不是實際 token 帳單。'),
7:('public-site/gas-source/Aiservice.gs','askAssistant','公開助理由固定入口處理，不能憑教學圖擴增正式寫入權限。'),
8:('scripts/check_tech_chapters.py','assert','回歸腳本檢查既有章節與契約；通過不等於模型準確率提高。'),
9:('public-site/gas-source/TechCaseStudies.html','紅海','相同字形要按股票語境與官方名稱分流。'),
10:('public-site/gas-source/TechCaseStudies.html','namecase','互動示例與節目原話分開；未核對的數字不能補成真實成交。'),
11:('scripts/check_gate_audit_tolerance.js','assert','匿名候選須符合原句與行情條件，單靠鄰近畫面不能下結論。'),
12:('public-site/gas-source/Tech.html','tech-subject','外部籌碼、觀眾提問與講者操作不能共用主體。'),
13:('public-site/gas-source/TechCaseStudies.html','僅一票有效','有效票、多數與可重用快取是三個不同條件。'),
14:('public-site/gas-source/Tech.html','tech-source-priority','同日來源仍要核對時間與部位，不能把晚間回顧當成新成交。'),
15:('public-site/gas-source/Tech.html','tech-public-notes','公開文字要守住來源、因果、主詞、套話與公開邊界。'),
16:('public-site/gas-source/Tech.html','tech-claim-verification','候選提名和有證據支持的投資看法分開。'),
17:('public-site/gas-source/Tech.html','tech-trade-boundaries','部分賣出與全數出場不同，條件句不等於已成交。'),
18:('.github/workflows/public-site.yml','deploy-pages','程式上 main 之後還有建置與部署；Apps Script 和 Worker 分別發布。'),
19:('scripts/check_review_history.cjs','assert','修改紀錄的契約與寄送帳本不同；網站修正不表示重新寄信。'),
20:('public-site/gas-source/SheetService.gs','原文指紋','換稿必須區分來源指紋，舊工單不能無條件蓋回新稿。'),
21:('scripts/check_tracker_expiry.cjs','assert','追蹤期限有自己的回歸檢查；本頁示意不更改成本與報酬公式。'),
22:('pipeline/pipeline.py','def sheets_retry','讀寫重試由程式控制，展示動畫不會觸發正式重跑。'),
23:('scripts/audit_tech_layout.py','def check','介面修正後跑契約檢查，還要另外到正式瀏覽器驗收。'),
24:('public-site/gas-source/Config.gs','var DISCLAIMER','本站是第三方整理；節目、AI 整理和投資決策的責任不同。'),
25:('.github/workflows/screen-identify.yml','name:','畫面辨識有獨立工作流；片內時間必須連同來源影片識別。')}

PHOTO.update({1:'ch01-search-20261204.webp',9:'ch09-alias-20261204.webp',19:'ch19-review-20261204.webp',21:'ch21-tracker-20261204.webp',23:'ch23-menu-20261204.webp'})

def proof(n):
 path,needle,why=PROOF[n];p=R/path
 if not p.exists():raise ValueError(path)
 lines=p.read_text(encoding='utf-8').splitlines(); hits=[i for i,x in enumerate(lines) if needle.lower() in x.lower()]
 if not hits:raise ValueError((path,needle))
 i=hits[0]; start=max(0,i-1);chunk=lines[start:min(len(lines),i+4)]
 # Long minified HTML is represented by a bounded literal excerpt, never relabeled a screenshot.
 if path.endswith('Tech.html'):
  source=BeautifulSoup(p.read_text(encoding='utf-8'),'html.parser').select_one('#'+needle)
  paras=source.select('[data-content-id]') if source else []
  text='\n'.join(x.get_text(' ',strip=True) for x in paras[:2])[:550]
 else:
  text='\n'.join(f'{start+j+1}: {x[max(0,x.lower().find(needle.lower())-50):][:180] if len(x)>260 else x}' for j,x in enumerate(chunk))
 return f'<aside class="chapter-proof" data-evidence-kind="source-rule"><h3>痛點實證 · 可回查依據</h3><p>{e(why)}</p><details><summary>查看依據片段</summary><pre><code>{e(text)}</code></pre></details><p class="proof-caption">2026/12/04 查碼 · <a href="https://github.com/Lee200202/Stock/blob/main/{path}#L{i+1}" target="_blank" rel="noopener">{e(path)}:{i+1}</a>。規則依據，非當日成功日誌。</p></aside>'

doc=BeautifulSoup((B/'Tech.html').read_text(encoding='utf-8'),'html.parser'); manifest=[]
for ch in doc.select('[data-chapter]'):
 n=int(ch['data-chapter']);flow=ch.select_one('[data-tech-flow]');items=json.loads(flow['data-flow-steps'])
 # Idempotent against a previously refined diagram.
 original=json.loads((R/'docs/tech-flow-spec-20261203.json').read_text(encoding='utf-8'))
 items=[dict(original['steps'][k],key=k) for k in original['flows'][ch['id']]]
 selected=[items[i] for i in SELECT[n]];kind=TYPES[n]
 if n in BRANCH:
  for it,(label,op,done) in zip(selected,BRANCH[n]):it.update(label=label,op=op,done=done)
 flow['data-flow-steps']=json.dumps(selected,ensure_ascii=False);flow['data-flow-layout']=kind
 flow['aria-label']=NAMES[kind]+'教學示意';flow.select_one('figcaption b').string=NAMES[kind]
 flow.select_one('.flow-intro').string='點選標記查看依據；這是操作示意，不會執行正式工作。'
 mp=flow.select_one('.flow-map');old=list(mp.select('[data-flow-index]'));mp.clear()
 if kind=='inline':
  q=doc.new_tag('p',attrs={'class':'semantic-quote'});q.string=EXAMPLES[n];mp.append(q)
 if kind=='lanes':
  lanes={8:['固定輸入與隔離答案','成對評估與未見回歸'],11:['原句與前日收盤依據','持股候選與唯一性核對'],20:['目前原稿與工單','新稿閘門與舊寫入阻擋'],25:['影片識別與逐字稿','畫面觀測與時間對齊']}[n]
  for j,title in enumerate(lanes):
   lane=doc.new_tag('div',attrs={'class':'semantic-lane'});h=doc.new_tag('h4');h.string=title;lane.append(h);mp.append(lane)
 for j,i in enumerate(SELECT[n]):
  node=next((x for x in old if x.select_one('strong').get_text(strip=True)==items[i]['label']),None)
  if node is None:node=next(x for x in old if int(x['data-flow-index'])==j)
  node['data-flow-index']=str(j);node['aria-current']='step' if j==0 else 'false';node.select_one('.flow-num').string=f'{j+1:02}';node.select_one('strong').string=selected[j]['label']
  if node.select_one('.flow-connector'):node.select_one('.flow-connector').decompose()
  if kind=='lanes':
   first_keys={8:{'blind','freeze'},11:{'origin','lastclose'},20:{'hash','cursor','same','resume'},25:{'source','transcript','align'}}[n]
   mp.select('.semantic-lane')[0 if selected[j]['key'] in first_keys else 1].append(node)
  else:mp.append(node)
 if kind=='branch':
  g=BeautifulSoup('<svg class="semantic-branches" viewBox="0 0 800 80" preserveAspectRatio="none" aria-hidden="true"><path d="M400 0V25H133V80M400 25V80M400 25H667V80" fill="none" stroke="currentColor" stroke-width="1.5"/></svg>','html.parser').svg;mp.insert(0,g)
 if kind=='loop':
  q=doc.new_tag('p',attrs={'class':'semantic-limit'});q.string='終止：成功就停止；非暫時性錯誤或到達程式上限就待核。此處不設定正式重試次數。';mp.append(q)
 flow.select_one('.flow-position').string=f'1 / {len(selected)}'
 for x in ch.select('.chapter-proof'):x.decompose()
 summary=ch.select_one('.reader-summary');summary.insert_after(BeautifulSoup(proof(n),'html.parser'))
 for x in ch.select('.reader-figure'):x.decompose()
 filename=PHOTO.get(n,f'ch{n:02}-structure.svg')
 if n not in PHOTO:
  # Unique explanatory artwork uses the chapter's own labels, not a reused generic photo.
  labels=[x['label'] for x in selected[:4]];title=ch.select_one('h2').get_text(' ',strip=True)
  svg=f'<svg xmlns="http://www.w3.org/2000/svg" width="1100" height="380" viewBox="0 0 1100 380"><rect width="1100" height="380" fill="#eff3ef"/><text x="52" y="72" font-family="sans-serif" font-size="25" fill="#143e36">{e(title)}</text><path d="M65 200H1035" stroke="#8ca99e" stroke-width="2"/>'
  for j,label in enumerate(labels):
   x=80+j*260;svg+=f'<circle cx="{x}" cy="200" r="13" fill="#04795c"/><text x="{x}" y="165" font-family="sans-serif" font-size="18" fill="#526961">{j+1:02}</text><text x="{x}" y="252" font-family="sans-serif" font-size="20" fill="#143e36">{e(label)}</text>'
  svg+='<text x="52" y="340" font-family="sans-serif" font-size="16" fill="#526961">結構示意 · 非執行紀錄</text></svg>'; (A/filename).write_text(svg,encoding='utf-8')
 real=n in {1,9,10,18,19,21,23,25};caption=('正式'+('後台摘要' if n==19 else '公開畫面')+' · '+('2026/12/04' if n in {1,9,19,21,23} else '2026/12/03')+' 留存；點圖可放大。' if real else '結構示意 · 按本章規則繪製，非實際執行畫面。' if filename.endswith('.svg') else 'AI 概念示意 · 實體物件比喻，不是後台或執行證據。')
 fig=BeautifulSoup(f'<figure class="reader-figure"><img loading="lazy" src="https://lee200202.github.io/Stock/assets/tech-book/{filename}" alt="{e(ch.select_one("h2").get_text(" ",strip=True))}：{e(caption)}"><figcaption>{caption}</figcaption></figure>','html.parser').figure
 ch.select_one('.chapter-proof').insert_after(fig)
 if n==1:
  more=BeautifulSoup('<details class="source-availability"><summary>來源回查：本次公開列表觀察</summary><figure><img loading="lazy" src="https://lee200202.github.io/Stock/assets/tech-book/ch01-youtube-list-20261204.webp" alt="2026/12/04 YouTube 頻道直播列表的公開範圍"><figcaption>2026/12/04 實拍：列表可見 11/30–12/04 五個日期，12/03 有上、下兩段。這只證明當時可見範圍，不能證明固定五日刪片政策；舊片是否可回看須逐一查原連結。</figcaption></figure><a href="https://www.youtube.com/channel/UCPqyYS3n6yyXL2jygauXpzg/streams" target="_blank" rel="noopener">查看原公開頻道</a></details>','html.parser')
  for old in ch.select('.source-availability'):old.decompose()
  fig.insert_after(more)
 if n==2:
  for old in ch.select('.admin-stage-proof'):old.decompose()
  fig.insert_after(BeautifulSoup('<figure class="admin-stage-proof"><img loading="lazy" src="https://lee200202.github.io/Stock/assets/tech-book/ch02-admin-stages-20261204.webp" alt="2026/12/04 後台分開顯示排程、取稿、判讀、寄送與資料狀態"><figcaption>2026/12/04 後台實拍，僅保留階段狀態與耗時；未含私人原文或個資。排程正常，不表示取稿與寄送已完成。</figcaption></figure>','html.parser'))
 manifest.append({'chapter':n,'layout':kind,'steps':len(selected),'image':filename,'kind':'capture' if real else 'structure' if filename.endswith('.svg') else 'AI concept','source':PROOF[n][0],'note':PROOF[n][2]})
for old in doc.select('.cloud-handoff'):old.decompose()
def handoff(chapter,title,lanes,note):
 markup='<section class="cloud-handoff"><h3>'+title+'</h3>'
 for label,steps in lanes:
  markup+='<div class="handoff-lane"><h4>'+label+'</h4><ol>'+''.join('<li>'+e(x)+'</li>' for x in steps)+'</ol></div>'
 markup+='<p>'+note+'</p></section>'
 doc.select_one(f'[data-chapter="{chapter}"] [data-tech-flow]').insert_after(BeautifulSoup(markup,'html.parser'))
handoff(18,'程式發布：三條獨立交付線',[
 ('公開網站',['main 提交','Actions 檢查與組裝','Pages 部署','瀏覽器載入新版']),
 ('Apps Script',['同步 HEAD','建立不可變版本','擁有者切換原 /exec','正式網址讀回']),
 ('Worker',['API 原始碼','建置與獨立部署','Worker 正式讀回'])],
 '依據：.github/workflows/public-site.yml 與專案發布技能。建立 GAS 版本不等於正式切換，Pages 成功也不表示另外兩條線已更新。')
handoff(2,'每日內容：資料與複核分開接手',[
 ('公開資料',['來源與原稿','判讀及證據核對','Apps Script 資料','Worker 公開讀取','前台呈現']),
 ('雲端複核',['讀取目前主表路由','凍結原稿與獨立判讀','提出差異與修正計畫','Actions 守門與套用','正式內容讀回'])],
 '依據：scripts/daily_review/common.py 的 open_book → pipeline.open_sheets → main_volumes.active_id，以及 docs/雲端排程/雲端排程總覽.md。這是程式路徑，不代表每個雲端環境的變數已驗證；本次不執行複核或寄信。')
# Never repeat a time-limited availability assertion without the source's policy.
(B/'Tech.html').write_text(str(doc),encoding='utf-8')
(R/'docs/tech-semantic-manifest-20261204.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
print('Semantic diagrams:',len(manifest),'layouts:',len(set(TYPES.values())),'unique primary visuals:',len({x['image'] for x in manifest}))
