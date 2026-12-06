"""技術主線靜態關卡；--javascript 輸出交由 CUA 正式瀏覽器執行的唯讀量測。"""
import argparse,json,re,subprocess
from pathlib import Path
from bs4 import BeautifulSoup
ROOT=Path(__file__).resolve().parents[1]
AUDIT_JS=r'''() => {const root=document.querySelector('[data-tech-apple]');if(!root)return {error:'missing-tech-apple'};const visible=e=>!!(e.getClientRects().length&&getComputedStyle(e).display!=='none');const nodes=[...root.querySelectorAll('*')].filter(visible);return {viewport:innerWidth,overflow:document.documentElement.scrollWidth>innerWidth,stages:root.querySelectorAll('[data-apple-stage]').length,chapters:root.querySelectorAll('[data-apple-chapter]').length,stage:root.dataset.activeStage,motion:root.dataset.motion,sticky:getComputedStyle(root.querySelector('.apple-visual')).position,images:[...root.querySelectorAll('img[src]')].map(e=>({src:e.getAttribute('src'),loaded:e.complete&&e.naturalWidth>0})),runningFlows:root.querySelectorAll('[data-flow-running="true"]').length,smallText:nodes.filter(e=>e.matches('p,.pill-btn')&&Number.parseFloat(getComputedStyle(e).fontSize)<12).length,links:[...root.querySelectorAll('a')].some(e=>getComputedStyle(e).textDecorationLine.includes('underline'))};}'''
def check():
 source=(ROOT/'public-site/gas-source/TechApple.html').read_text(encoding='utf-8');s=BeautifulSoup(source,'html.parser');root=s.select_one('[data-tech-apple]')
 assert root and len(root.select('[data-apple-stage]'))==6
 assert [int(c['data-apple-chapter']) for c in root.select('[data-apple-chapter]')]==list(range(1,13))
 assert len(root.select('.apple-leaf[aria-expanded]'))==5 and len(root.select('.apple-gates li'))==5
 assert len(root.select('[data-apple-nav]'))==6
 for a in root.select('[data-apple-nav]'):assert root.select_one(a['href'])
 for im in root.select('img[src]'):
  file=ROOT/'public-site/assets/tech-book'/im['src'].split('/')[-1];assert file.exists() and im.get('alt') and im.get('loading')=='lazy',file
 assert len(root.select('.apple-proof-grid img'))==3
 legacy=BeautifulSoup((ROOT/'public-site/gas-source/Tech.html').read_text(encoding='utf-8'),'html.parser')
 chapter_count=len(legacy.select('[data-chapter]'))  # v245：章數由章節書決定（第 26 章布林通道形態）
 assert len(legacy.select('[data-chapter] [data-tech-flow]'))==chapter_count
 assert len(root.select('.apple-visual [data-tech-flow]'))==6
 for flow in list(root.select('[data-tech-flow]'))+list(legacy.select('[data-tech-flow]')):
  items=json.loads(flow['data-flow-steps']);assert 3<=len(items)<=8
  assert len(flow.select('[data-flow-index]'))==len(items)
  assert len({i['icon'] for i in items})>=2
  assert all(len(i['op'])>=8 and len(i['done'])>=8 for i in items)
  assert flow.select_one('[data-flow-play]') and flow.select_one('[data-flow-replay]')
  assert not flow.select('[data-flow-prev],[data-flow-next]')
 reader=BeautifulSoup((ROOT/'public-site/gas-source/TechReader.html').read_text(encoding='utf-8'),'html.parser')
 assert len(legacy.select('[data-reader-exercise]'))==chapter_count
 assert {e['data-reader-exercise'] for e in legacy.select('[data-reader-exercise]')}=={'table','compare','rules','timeline','namecase','votecase'}
 for script in reader.select('script'):
  r=subprocess.run(['node'],input='new Function('+json.dumps(script.text)+')',text=True,capture_output=True);assert r.returncode==0,r.stderr
 cases=BeautifulSoup((ROOT/'public-site/gas-source/TechCaseStudies.html').read_text(encoding='utf-8'),'html.parser')
 for script in cases.select('script'):
  r=subprocess.run(['node'],input='new Function('+json.dumps(script.text)+')',text=True,capture_output=True);assert r.returncode==0,r.stderr
 engine=BeautifulSoup((ROOT/'public-site/gas-source/TechFlows.html').read_text(encoding='utf-8'),'html.parser')
 for script in engine.select('script'):
  r=subprocess.run(['node'],input='new Function('+json.dumps(script.text)+')',text=True,capture_output=True);assert r.returncode==0,r.stderr

 assert 'prefers-reduced-motion' in source and 'visibilitychange' in source and 'requestAnimationFrame' in source
 assert not re.search('[\U0001F000-\U0001FAFF]',source)
 assert 'opacity: 0;' not in source and 'opacity:0;' not in source,'內容不可預設透明'
 for script in s.select('script'):
  r=subprocess.run(['node'],input='new Function('+json.dumps(script.text)+')',text=True,capture_output=True);assert r.returncode==0,r.stderr
 diagrams=legacy.select('[data-flow-layout]')
 assert len(diagrams)==chapter_count and len({d['data-flow-layout'] for d in diagrams})==6
 images=legacy.select('[data-chapter] .reader-figure img')
 assert len(images)==25 and len({i['src'] for i in images})==25
 for im in images:
  assert (ROOT/'public-site/assets/tech-book'/im['src'].split('/')[-1]).exists()
  assert int(im.get('width',0))>0 and int(im.get('height',0))>0,'主圖須在下載前預留尺寸'
 assert len(legacy.select('.chapter-proof[data-evidence-kind]'))>=chapter_count
 home_images=root.select('.apple-visual .reader-stage-picture img')
 assert len(home_images)==6 and len({i['src'] for i in home_images})==6
 assert not ({i['src'] for i in home_images}&{i['src'] for i in images}), '首頁照片不得重複章節主圖'
 assert not root.select('[data-apple-source],.apple-hero [data-reader-book]'), '同階段已有章節清單，不重複入口'
 for script in BeautifulSoup((ROOT/'public-site/gas-source/TechSemantic.html').read_text(encoding='utf-8'),'html.parser').select('script'):
  result=subprocess.run(['node'],input='new Function('+json.dumps(script.text)+')',text=True,capture_output=True);assert result.returncode==0,result.stderr
 # v239: every chapter is reachable from the home page; each layout carries the data its renderer needs.
 home=[int(a['data-home-chapter']) for a in root.select('.apple-stage-chapters a[data-home-chapter]')]
 assert sorted(home)==list(range(1,chapter_count+1)),home
 for a in root.select('.apple-stage-chapters a'):assert re.fullmatch(r'#tech-ch-\d\d',a['href'])
 for d in diagrams:
  kind=d['data-flow-layout'];n=len(d.select('[data-flow-index]'))
  if kind=='branch':assert d.get('data-branch-question') and len(d.select('[data-edge]'))==n-1
  if kind=='inline':assert len(json.loads(d['data-inline-cases'])['cases'])>=2
  if kind=='lanes':cfg=json.loads(d['data-lanes']);assert len(cfg['lanes'])>=2 and len(cfg['modes'])==2==len(cfg['notes'])
  if kind=='layers':assert d.get('data-layer-style') in ('stack','capacity') and d.get('data-layer-note')
  if kind=='loop':assert '終止' in d.get('data-loop-limit','')
 semantic=(ROOT/'public-site/gas-source/TechSemantic.html').read_text(encoding='utf-8')
 assert 'techDecardV239' in semantic and 'google.script.url.getLocation' in semantic and '__activateTab' in semantic
 assert not re.search('[\U0001F300-\U0001FAFF☀-➿]',semantic+source+legacy.decode())
 for script in BeautifulSoup(semantic,'html.parser').select('script'):
  r=subprocess.run(['node'],input='new Function('+json.dumps(script.text)+')',text=True,capture_output=True);assert r.returncode==0,r.stderr
 print(f'Tech: {chapter_count} chapters / 6 semantic layouts / 3–8 steps / 25 unique primary visuals / traceable source evidence PASS')
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--javascript',action='store_true');a=p.parse_args();print(AUDIT_JS) if a.javascript else check()
