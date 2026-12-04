"""Apply the compact overlay reader after regenerating flows and chapter content."""
from pathlib import Path
from bs4 import BeautifulSoup
r=Path(__file__).resolve().parents[1];base=r/'public-site/gas-source'
p=base/'Index.html';s=p.read_text(encoding='utf-8');s=s.replace('<nav class="tech-view-nav" aria-label="技術說明視圖"><a class="pill-btn" href="#tech" data-reader-home>技術說明首頁</a><a class="pill-btn" href="#tech-ch-01" data-reader-book>完整25章手冊</a></nav>','')
s=s.replace('<div class="reader-layout"><aside','<dialog id="readerMenu" aria-labelledby="readerMenuTitle"><header class="reader-menu-head"><h2 id="readerMenuTitle">章節目錄</h2><button type="button" data-reader-close aria-label="關閉章節目錄">關閉</button></header><aside')
s=s.replace('<details class="reader-catalog" open><summary>章節目錄與篩選</summary>','').replace('</details></aside><div class="reader-main"><a class="pill-btn reader-return" href="#tech" data-reader-home>返回技術說明首頁</a>','</aside></dialog><div class="reader-layout"><div class="reader-main"><div class="reader-toolbar"><button type="button" id="readerMenuToggle" aria-label="開啟章節目錄" aria-haspopup="dialog" aria-controls="readerMenu" aria-expanded="false"><svg viewBox="0 0 24 24" aria-hidden="true" fill="currentColor"><circle cx="4" cy="12" r="1.8"/><circle cx="12" cy="12" r="1.8"/><circle cx="20" cy="12" r="1.8"/></svg></button><a class="pill-btn reader-return" href="#tech" data-reader-home>返回技術說明首頁</a></div>')
s=s.replace('<a class="pill-btn reader-return" href="#tech" data-reader-home>返回技術說明首頁</a></div></div></section>','</div></div></section>')
s=s.replace("<?!= include('TechReader'); ?>","<?!= include('TechReader'); ?>\n    <?!= include('TechCaseStudies'); ?>") if "include('TechCaseStudies')" not in s else s
p.write_text(s,encoding='utf-8')
p=base/'TechReader.html';s=p.read_text(encoding='utf-8');a=s.find("var catalog=book.querySelector('.reader-catalog')");b=s.index('function sync(scroll)',a) if a>=0 else -1;replacement="var menu=document.getElementById('readerMenu'),menuToggle=document.getElementById('readerMenuToggle');menuToggle.addEventListener('click',function(){menu.showModal();menu.scrollTop=0;menuToggle.setAttribute('aria-expanded','true');search.focus({preventScroll:true});});menu.querySelector('[data-reader-close]').addEventListener('click',function(){menu.close();});menu.addEventListener('close',function(){menuToggle.setAttribute('aria-expanded','false');menuToggle.focus({preventScroll:true});});menu.addEventListener('click',function(e){var b=menu.getBoundingClientRect();if(e.target===menu&&(e.clientX>b.right||e.clientX<b.left||e.clientY>b.bottom))menu.close();});\n"+s[b:] if a>=0 else s
s=replacement
s=s.replace("document.querySelector('[data-reader-home]').setAttribute('aria-current',isBook?'false':'page');document.querySelector('[data-reader-book]').setAttribute('aria-current',isBook?'page':'false');",'')
s=s.replace("function go(hash){if(small.matches)catalog.open=false;history", "function go(hash){if(menu.open)menu.close();history")
css='''
/* v237: a single overlay menu leaves the article at full width. */
#p-tech .reader-layout{display:block}#p-tech .reader-main{width:100%;max-width:none}#p-tech .reader-toolbar{display:flex;align-items:center;gap:12px;position:sticky;top:74px;z-index:35;padding:8px 0;background:var(--bg)}#p-tech .reader-toolbar .reader-return{margin:0}#readerMenuToggle{display:grid;place-items:center;width:44px;height:44px;flex:none;padding:11px;border:1px solid var(--rule);border-radius:50%;background:var(--panel);color:var(--ink);cursor:pointer}#readerMenuToggle svg{width:22px;height:22px}
#p-tech #readerMenu{position:fixed;inset:0 auto 0 0;margin:0;width:min(360px,90vw);max-width:90vw;height:100dvh;max-height:100dvh;padding:0;border:1px solid var(--rule);border-radius:0 22px 22px 0;background:var(--panel);color:var(--ink);overflow:auto}#readerMenu[open]{animation:reader-menu-in .2s ease-out}#readerMenu::backdrop{background:rgb(0 0 0/.22)}#readerMenu .reader-menu-head{position:sticky;top:0;display:flex;align-items:center;justify-content:space-between;padding:18px;gap:12px;background:var(--panel);z-index:2;border-bottom:1px solid var(--rule)}#readerMenuTitle{font-size:calc(16px * var(--rd-fs,1));margin:0}#readerMenu [data-reader-close]{min-height:44px;border:1px solid var(--rule);border-radius:999px;background:var(--panel-2);color:var(--ink);padding:8px 16px;cursor:pointer}#readerMenu .reader-sidebar{position:static;max-height:none;overflow:visible;border:0;border-radius:0}#readerMenu .reader-sidebar nav{display:grid;grid-template-columns:1fr;max-height:none;overflow:visible}
@keyframes reader-menu-in{from{transform:translateX(-100%)}to{transform:translateX(0)}}
#p-tech .reader-main .tech-book{font-size:calc(14px * var(--rd-fs,1))}#p-tech .reader-summary{gap:12px;margin:16px 0 22px}#p-tech .reader-summary>section{padding:14px}#p-tech .reader-summary h3{font-size:calc(12.5px * var(--rd-fs,1));margin-bottom:8px}#p-tech .reader-summary p{font-size:calc(13.5px * var(--rd-fs,1));line-height:1.65}#p-tech .reader-exercise{padding:18px;margin:22px 0}#p-tech .reader-exercise h3{font-size:calc(17px * var(--rd-fs,1));margin:0 0 12px}#p-tech .reader-exercise p,#p-tech .reader-exercise td,#p-tech .reader-exercise th,#p-tech .reader-lab-result{font-size:calc(12.5px * var(--rd-fs,1));line-height:1.65}.reader-lab-result,.reader-compare-grid>div{padding:14px}.reader-rule-list input{width:18px;height:18px}
#p-tech .reader-main .tech-detail-flow{padding:18px}#p-tech .reader-main .flow-map{gap:10px}#p-tech .reader-main .flow-node{min-height:76px;padding:9px 7px;gap:5px}#p-tech .reader-main .flow-node>svg:not(.flow-connector){width:20px;height:20px}#p-tech .reader-main .flow-node strong{font-size:calc(12px * var(--rd-fs,1));line-height:1.35}#p-tech .reader-main .flow-num{font-size:calc(10px * var(--rd-fs,1))}#p-tech .reader-main .flow-detail{margin-top:12px;padding-top:12px}#p-tech .reader-main .flow-current-title{font-size:calc(13px * var(--rd-fs,1))}#p-tech .reader-main .flow-operation,#p-tech .reader-main .flow-done{font-size:calc(12px * var(--rd-fs,1));line-height:1.6}#p-tech .reader-main .tech-detail-flow>figcaption{font-size:calc(14px * var(--rd-fs,1))!important;margin-bottom:12px!important}#p-tech .reader-main .flow-toolbar{margin-top:12px}.reader-main .flow-toolbar button{font-size:calc(12px * var(--rd-fs,1))}
@media(max-width:600px){#p-tech .reader-toolbar{top:64px}#p-tech .reader-summary{grid-template-columns:1fr}#p-tech .reader-main .flow-node{min-height:76px}#p-tech .reader-main .reader-summary>section{padding:12px}}
@media(prefers-reduced-motion:reduce){#readerMenu[open]{animation:none}}
'''
s=s.replace('</style>',css+'</style>') if 'v237: a single overlay' not in s else s;p.write_text(s,encoding='utf-8')
# Remove repeated illustration assignments; keep one placement of each documentary image in the book.
p=base/'Tech.html';s=BeautifulSoup(p.read_text(encoding='utf-8'),'html.parser');keep={1,2,10,18,19,25};removed=[]
for ch in s.select('[data-chapter]'):
 n=int(ch['data-chapter']);fig=ch.select_one('.reader-figure')
 if fig and n not in keep:fig.decompose();removed.append(n)
 if n==25 and fig:
  for sub in fig.select(':scope > figure'):
   if sub.img and 'admin-progress' in sub.img['src']:sub.decompose()
for n,kind in [(9,'namecase'),(13,'votecase')]:
 lab=s.select_one(f'[data-chapter="{n}"] [data-reader-exercise]');lab['data-reader-exercise']=kind;lab.attrs.pop('data-reader-data',None);lab.select_one('h3').string='實務案例';lab.select_one('p').clear();lab.select_one('p').append('切換案例，看依據如何改變結果。');ui=lab.select_one('.reader-lab-ui');ui.clear()
p.write_text(str(s),encoding='utf-8')
print('Removed repeated book images from chapters:',removed)
# All step buttons already select a step; duplicate previous/next controls are unnecessary.
for name in ['Tech.html','TechApple.html']:
 p=base/name;s=BeautifulSoup(p.read_text(encoding='utf-8'),'html.parser')
 for b in s.select('[data-flow-prev],[data-flow-next]'):b.decompose()
 p.write_text(str(s),encoding='utf-8')
p=base/'TechFlows.html';s=p.read_text(encoding='utf-8');start=s.find("root.querySelector('[data-flow-prev]')");end=s.index("play.addEventListener",start) if start>=0 else -1;s=s[:start]+s[end:] if start>=0 else s;p.write_text(s,encoding='utf-8')

# Keep the generic step-by-step version available without crowding the two case studies.
p=base/'Tech.html';doc=BeautifulSoup(p.read_text(encoding='utf-8'),'html.parser')
for n in [9,13]:
 ch=doc.select_one(f'[data-chapter="{n}"]');flow=ch.select_one('[data-tech-flow]')
 if not flow.find_parent('details',class_='reader-flow-details'):
  d=doc.new_tag('details',attrs={'class':'reader-flow-details'});summary=doc.new_tag('summary');summary.string='查看逐步查核流程';d.append(summary);flow.replace_with(d);d.append(flow)
for n in [9,13]:
 ch=doc.select_one(f'[data-chapter="{n}"]');d=ch.select_one('.reader-flow-details');d.extract();ch.select_one('[data-reader-exercise]').insert_after(d)
for pager in doc.select('.book-pager'):
 for b in pager.select('button[data-open-contents],a[href="#book-index"]'):b.decompose()
p.write_text(str(doc),encoding='utf-8')

# Last pass uses each chapter's natural structure, rather than the seed grid.
import runpy
runpy.run_path(str(r/'scripts/refine_tech_semantics.py'))
runpy.run_path(str(r/'scripts/refine_tech_decard.py'))
runpy.run_path(str(r/'scripts/refine_tech_home_media.py'))
runpy.run_path(str(r/'scripts/apply_tech_image_dimensions.py'))
