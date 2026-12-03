"""新版六階段技術頁寬版契約；實際尺寸由 CUA 瀏覽器驗收。"""
from pathlib import Path
import argparse
from bs4 import BeautifulSoup
ROOT=Path(__file__).resolve().parents[1]
MEASURE_JS=r'''()=>{const root=document.querySelector('[data-tech-apple]');const out=[];for(const e of root.querySelectorAll('.apple-chapter>p,.apple-step,.apple-visual,.apple-proof-grid')){if(!e.getClientRects().length)continue;const r=e.getBoundingClientRect(),p=e.parentElement,ps=getComputedStyle(p),pr=p.getBoundingClientRect(),inner=pr.width-Number.parseFloat(ps.paddingLeft)-Number.parseFloat(ps.paddingRight);if(e.matches('.apple-chapter>p')&&r.width<inner*.98)out.push({element:e.tagName,width:r.width,parent:inner});}return {viewport:innerWidth,pageWidth:document.documentElement.scrollWidth,narrowParagraphs:out};}'''
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--javascript',action='store_true');a=p.parse_args()
 if a.javascript:print(MEASURE_JS)
 else:
  s=(ROOT/'public-site/gas-source/TechApple.html').read_text(encoding='utf-8')
  assert '.apple-scrolly{display:grid;' in s and 'position:sticky' in s
  assert '@media(max-width:1050px)' in s and '@media(max-width:760px)' in s
  assert 'max-width:100%' in s and 'minmax(0,' in s
  assert 'height:auto' in s and 'overflow-wrap:anywhere' in s
  print('Tech Apple full-width contracts PASS; CUA widths: 1916/1440/1280/768/375, large fonts')
