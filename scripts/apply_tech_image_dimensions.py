"""Reserve image space before download; dimensions are measured asset metadata."""
from pathlib import Path
from bs4 import BeautifulSoup
import json
R=Path(__file__).resolve().parents[1]
dims=json.loads((R/'docs/tech-image-dimensions-20261204.json').read_text(encoding='utf-8'))
path=R/'public-site/gas-source/Tech.html';d=BeautifulSoup(path.read_text(encoding='utf-8'),'html.parser');count=0
for im in d.select('.reader-figure img'):
 name=im['src'].split('/')[-1];w,h=dims[name]
 im['width']=str(w);im['height']=str(h);im['decoding']='async';count+=1
path.write_text(str(d),encoding='utf-8')
assert count==25
print('Reserved intrinsic space for 25 chapter images')
