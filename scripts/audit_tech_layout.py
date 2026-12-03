"""技術主線靜態關卡；--javascript 輸出交由 CUA 正式瀏覽器執行的唯讀量測。"""
import argparse,json,re,subprocess
from pathlib import Path
from bs4 import BeautifulSoup
ROOT=Path(__file__).resolve().parents[1]
AUDIT_JS=r'''() => {const root=document.querySelector('[data-tech-apple]');if(!root)return {error:'missing-tech-apple'};const visible=e=>!!(e.getClientRects().length&&getComputedStyle(e).display!=='none');const nodes=[...root.querySelectorAll('*')].filter(visible);return {viewport:innerWidth,overflow:document.documentElement.scrollWidth>innerWidth,stages:root.querySelectorAll('[data-apple-stage]').length,chapters:root.querySelectorAll('[data-apple-chapter]').length,stage:root.dataset.activeStage,motion:root.dataset.motion,sticky:getComputedStyle(root.querySelector('.apple-visual')).position,images:[...root.querySelectorAll('img[src]')].map(e=>({src:e.getAttribute('src'),loaded:e.complete&&e.naturalWidth>0})),animations:[...root.querySelectorAll('.apple-flow-node')].filter(e=>getComputedStyle(e).animationName!=='none').length,smallText:nodes.filter(e=>e.matches('p,.pill-btn')&&Number.parseFloat(getComputedStyle(e).fontSize)<12).length,links:[...root.querySelectorAll('a')].some(e=>getComputedStyle(e).textDecorationLine.includes('underline'))};}'''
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
 assert 'prefers-reduced-motion' in source and 'visibilitychange' in source and 'requestAnimationFrame' in source
 assert not re.search('[\U0001F000-\U0001FAFF]',source)
 assert 'opacity: 0;' not in source and 'opacity:0;' not in source,'內容不可預設透明'
 for script in s.select('script'):
  r=subprocess.run(['node'],input='new Function('+json.dumps(script.text)+')',text=True,capture_output=True);assert r.returncode==0,r.stderr
 print('Tech Apple: 6 stages / 12 chapters / 5 flips / 5 gates / 3 real captures / motion fallback PASS')
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--javascript',action='store_true');a=p.parse_args();print(AUDIT_JS) if a.javascript else check()
