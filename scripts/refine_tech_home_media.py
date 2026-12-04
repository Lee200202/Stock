"""Keep six home photographs separate from the 25 chapter primary visuals.

Also remove duplicate chapter links now that every home stage lists its chapters.
Run last, after refine_tech_decard.py. This pass never changes model/data logic.
"""
from pathlib import Path
from bs4 import BeautifulSoup
import json
R=Path(__file__).resolve().parents[1];p=R/'public-site/gas-source/TechApple.html'
d=BeautifulSoup(p.read_text(encoding='utf-8'),'html.parser')
MEDIA=[
 ('main01-source.webp','原稿先保存，再開始整理；錄音與紙本各留來源。'),
 ('main02-screen.webp','逐支影片比對畫面與原稿，時間相近仍要確認來源相同。'),
 ('main03-identity.webp','把名稱、代號與上下文對在一起，不能只憑相似字形認股。'),
 ('main04-decision.webp','逐項核對證據；缺證據留待核，多數票也不能補出原句。'),
 ('main05-editor.webp','公開前刪去無依據的因果與套話，保留可回查的事實。'),
 ('main06-reading.webp','發布後按日期回查，將原稿、回合與最新行情分開核對。')]
removed=[]
for a in d.select('[data-apple-source],.apple-hero [data-reader-book]'):
 removed.append({'label':a.get_text(' ',strip=True),'target':a.get('href'),'reason':'同階段章節清單與首頁目錄已提供相同入口'});a.decompose()
for n,(filename,caption) in enumerate(MEDIA,1):
 for fig in [d.select_one(f'[data-apple-panel="{n}"] .reader-stage-picture'),d.select_one(f'[data-apple-stage="{n}"] .apple-mobile-visual .reader-stage-picture')]:
  assert fig is not None,(n,'missing stage picture')
  im=fig.img;im['src']='https://lee200202.github.io/Stock/assets/tech-book/'+filename
  im['alt']=f'AI 概念示意：{caption}';im['width']='1100';im['height']='619';im['decoding']='async';im['loading']='lazy'
  fig.figcaption.string='AI 概念示意 · '+caption
 for flow in d.select(f'[data-apple-panel="{n}"] [data-tech-flow],[data-apple-stage="{n}"] .apple-mobile-visual [data-tech-flow]'):
  flow.select_one('figcaption b').string='這一階段怎麼做'
  flow['aria-label']=f'第{n}階段逐步說明'
p.write_text(str(d),encoding='utf-8')
out=R/'docs/tech-home-media-20261204.json'
if not removed and out.exists():removed=json.loads(out.read_text(encoding='utf-8')).get('removedControls',[])
out.write_text(json.dumps({'media':[{'stage':n,'file':x[0],'caption':x[1],'kind':'AI concept'} for n,x in enumerate(MEDIA,1)],'removedControls':removed},ensure_ascii=False,indent=2),encoding='utf-8')
print('Installed six dedicated home visuals; removed',len(removed),'duplicate chapter-entry links')
