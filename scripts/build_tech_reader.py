"""Build the 25-chapter reader's editorial summaries and local-only exercises."""
from pathlib import Path
from bs4 import BeautifulSoup
import json,html
ROOT=Path(__file__).resolve().parents[1];base=ROOT/'public-site/gas-source'
meta=[
('查找一句原話，常要重聽整場。','把股票、日期、分類與原句連在一起。','查詢結果能回到來源與日期。'),
('來源、判讀與發布完成時間不同。','分開保存各段狀態，再串起同一天。','文章、通知與績效分別核對。'),
('整份資料塞進首屏，載入會拖慢。','先讀當頁需要的資料，詳細內容按需取得。','歷史速度樣本與目前狀態分開標示。'),
('快取很快，也可能拿到過期內容。','檢查有效期，必要時回來源重讀。','來源失敗時顯示缺值，不冒充即時。'),
('口語原稿很長，切開可能失去主詞。','保留原稿、上下文與本股證據。','能回到句子確認代名詞在說誰。'),
('輸入容量足夠，不代表模型一定讀對。','分開說明上下文、用量與處理限制。','章內用量為有日期的樣本，不代表每日固定值。'),
('模型看似能用工具，也可能越界。','由程式限定可讀的資料與可做的動作。','流程展示不呼叫模型、不寫資料或寄送。'),
('修好已見錯例，不代表未見日期也正確。','保留獨立判斷與成對評估。','來源修正與模型品質證明分開報告。'),
('同音股名和日常詞容易混淆。','用官方名錄、已確認別名與詞界核對。','搜尋容錯不等於新增一檔股票。'),
('四碼數字也可能是價位或張數。','先辨識單位、主詞與日期，再決定用途。','價差只列查核線索，不憑倍數換股。'),
('只說這檔，不能直接借前一張圖卡。','交叉看同時段畫面、原句與可核對證據。','身分不足就待核，不盲猜代號。'),
('外資賣出，不等於講者已經賣出。','先找操作主詞與時間，再判斷動作。','第三方動作與會員部位分開。'),
('多輪判讀仍可能互相矛盾。','比對獨立票型，再核對本股證據。','2比1當次定案與一致快取條件不同。'),
('通知先發生，影片可能晚到。','依同日時間、部位與來源順序合併。','公開頁不顯示非公開通知原文。'),
('分類正確，說明仍可能添入不存在的因果。','依五道品質關卡核對公開文字。','來源、因果、主詞、套話與公開邊界均需核對。'),
('候選名稱出現，不代表有公開看法。','先看來源與原句，再決定是否放行。','原公開候選與原本不公開的候選分開處理。'),
('回顧、條件與實際成交容易混在一起。','分清歷史、當下、條件與部分部位。','沒有實際動作，不當作今天已成交。'),
('程式測試成功，不代表正式網頁已更新。','分別核對候選、發布、部署與正式讀回。','建立Apps Script版本不等於切換正式部署。'),
('只剩修正後結果，就找不到當初分歧。','保留日期、原句、理由與修改前後。','修改網站不等於重新寄送通知。'),
('原稿已換新，舊工單仍可能完成。','寫回前重讀指紋，阻擋過期結果。','相同內容、換稿與取消工單各自處理。'),
('分批進出與回合日期會改變報酬。','按回合保留成本、取價日與出場依據。','績效是估算，未計費用、稅與滑價。'),
('失敗一個步驟，不應整天全部重跑。','保留檢查點，暫時故障延遲接續。','成功不重做；未完成項明確列出。'),
('舊問題緩解後，仍可能存在限制。','按問題回查來源、修正與回歸。','不把一次通過說成永久零錯。'),
('整理工具可能被誤認為投資建議。','公開來源、處理方式、作者與使用邊界。','第三方整理，不隸屬節目，也不保證投資結果。'),
('直播重開與匿名圖卡容易漏讀或錯接。','等同日各片就緒，逐支雙輪辨識再對回原稿。','兩輪、前後10秒與8秒檢查都有程式來源。')]
cases={
5:[('缺少前文','「這一檔可以再觀察。」','缺少前一段主詞，不能確認公司。'),('保留前文','「接著看甲公司。這一檔可以再觀察。」','主詞可對回甲公司；仍需確認原稿。'),('換題後','「甲公司先講到這裡。下一檔……」','換題後的數字不能直接接到甲公司。')],
11:[('只有代稱','「這一檔突破了。」','身分不足，保留待核。'),('畫面相符','同時段圖卡清楚顯示名稱與代號。','作為身分核對線索，仍對回說話時間。'),('證據衝突','畫面代號與同時段口述公司不同。','不能覆蓋既有身分，先列衝突待核。')],
12:[('外資動作','「外資今天賣很多。」','主體是外資，不直接判成講者賣出。'),('講者動作','「我們今天已經全部賣掉。」','核對本股、當日與部位後，才能判斷出場。'),('條件語句','「如果跌破再考慮賣。」','這是條件，不能算已成交。')],
15:[('補出因果','原稿只說上漲，草稿卻加上產業受惠。','刪掉沒有來源支持的原因。'),('跨股數字','甲公司的價位被寫到乙公司的說明。','回到本股段落重核，不跨股借用。'),('公開邊界','草稿含非公開通知原文。','公開頁只留允許的分類與說明。')],
17:[('回顧','「上次在低檔買過。」','歷史回顧，不是今天新增買入。'),('條件','「跌到這裡才考慮買。」','條件未證實成交，不當成買入。'),('部分部位','「先賣一半，其他留著。」','部分賣出不等於全數出清。')]}
rules={7:['工具在允許的唯讀範圍','本股證據可回查','沒有要求修改或寄送'],8:['來源與部位快照一致','人工答案與快取隔離','有未見日期回歸'],13:['本股原句足夠','票型有可採用結果','主體與日期一致'],14:['同一天與同一檔','事件時間已確認','公開邊界已檢查'],18:['來源與結構檢查通過','版面與連結檢查通過','正式部署已讀回'],22:['暫時故障原因已確認','已完成片段有保存','本次只接續未完成步驟']}
timelines={
2:[('來源','保存同日影片與原稿。'),('判讀','對回畫面、主體與本股證據。'),('公開','內容通過核對才呈現。'),('背景','行情與績效另列完成狀態。')],
19:[('保存差異','保留當時分類、原句與版本。'),('人工核對','回查完整來源與當時部位。'),('記下理由','記錄修改前後與原因。'),('正式讀回','確認網站現況；寄送帳本另查。')],
21:[('首次進場','建立本回合與進場取價日。'),('分批持有','保留加減碼與成本依據。'),('出場判定','明講賣出、轉觀望不碰或逾期未提及。'),('再次進場','出場後重新買入另開回合。')],
23:[('發現問題','保存日期、原句與可重現步驟。'),('定位原因','分開資料、規則與介面問題。'),('修正與回歸','驗證受影響範圍和既有功能。'),('公布限制','說清已改善與仍未完成項目。')],
25:[('同日全段','各支回放均就緒後才開始。'),('雙輪辨識','每支影片各讀兩輪，交叉核對。'),('鄰近核對','未配對處前後10秒重看；再檢查8秒鄰近代號。'),('逐列對齊','保留影片編號與片內時間，衝突不覆蓋。')]}
concept=['stage01-transcript-seal.webp','stage03-entity-loupe.webp','stage04-dual-tray-sort.webp','stage05-five-stamps-desk.webp']
s=BeautifulSoup((base/'Tech.html').read_text(encoding='utf-8'),'html.parser');chapters=s.select('[data-chapter]');cfg=[]
for i,ch in enumerate(chapters,1):
 for detail in ch.select('details.reader-flow-details'):
  summary=detail.select_one(':scope > summary')
  if summary:summary.decompose()
  detail.unwrap()
 stage=1 if i<=4 else 2 if i<=8 or i==25 else 3 if i<=12 else 4 if i<=14 else 5 if i<=18 else 6
 risk,solution,value=meta[i-1];cfg.append({'n':i,'id':ch['id'],'title':ch.select_one('h2')['data-toc'],'stage':stage})
 for old in ch.select('.reader-summary,.reader-exercise,.reader-figure'):old.decompose()
 summary='<div class="reader-summary">'+''.join(f'<section><h3>{h}</h3><p>{html.escape(t)}</p></section>' for h,t in [('痛點與風險',risk),('核心解法',solution),('驗證方式',value)])+'</div>'
 ch.select_one('.book-heading').insert_after(BeautifulSoup(summary,'html.parser'))
 if i in cases:
  rows=cases[i];kind='compare';data=rows;hint='切換情境，比較原句與核對結果。'
 elif i in rules:
  kind='rules';data=rules[i];hint='調整檢查條件，看哪些項目仍需核對。'
 elif i in timelines:
  kind='timeline';data=timelines[i];hint='依序查看每一階段保存或核對的內容。'
 else:
  kind='table';steps=json.loads(ch.select_one('[data-tech-flow]')['data-flow-steps']);data=[{'label':a['label'],'action':a['op'],'done':a['done'],'group':'依據' if j<3 else '處理' if j<6 else '結果'} for j,a in enumerate(steps)];hint='依資料角色篩選本章的檢查項目。'
 exercise=f'<section class="reader-exercise" data-reader-exercise="{kind}" data-reader-data="{html.escape(json.dumps(data,ensure_ascii=False),quote=True)}"><h3>本章操作</h3><p>{hint}<span class="reader-demo-label">規則示意，不是即時執行結果。</span></p><div class="reader-lab-ui"></div></section>'
 ch.select_one('[data-tech-flow]').insert_after(BeautifulSoup(exercise,'html.parser'))
 # Display conceptual metaphors as illustrations, never as system screenshots.
 if stage in [1,3,4,5]:
  filename=concept[{1:0,3:1,4:2,5:3}[stage]];caption={1:'概念圖：保存來源與原稿，才有後續回查依據。',3:'概念圖：像核對紙本名錄一樣，逐一確認名稱、主體與數字。',4:'概念圖：放行與待核分開，不讓缺證據的紀錄混進結果。',5:'概念圖：公開前逐項核對，完成後仍需正式讀回。'}[stage]+' 使用者提供的AI生成圖，非系統操作照片。'
 else:
  filename='screen-identify-frame.webp' if i in [5,11,25] else 'github-actions-workflow.webp' if i in [6,7,8,20,22] else 'admin-progress-masked.webp'
  caption={'screen-identify-frame.webp':'正式畫面：2026/12/03 直播11:27，台達電2308圖卡；用於說明畫面與原稿的身分核對。','github-actions-workflow.webp':'正式執行紀錄：2026/12/03 畫面辨識完成，耗時5分45秒；只代表該次工作。','admin-progress-masked.webp':'正式後台：2026/12/03 今日狀態，分列處理步驟與彙總；未包含私人欄位。'}[filename]
 fig=f'<figure class="reader-figure"><img loading="lazy" src="https://lee200202.github.io/Stock/assets/tech-book/{filename}" alt="{html.escape(caption)}"><figcaption>{html.escape(caption)}</figcaption></figure>'
 ch.select_one('.reader-summary').insert_after(BeautifulSoup(fig,'html.parser'))
(base/'Tech.html').write_text(str(s),encoding='utf-8');(ROOT/'docs/tech-reader-spec-20261203.json').write_text(json.dumps({'chapters':cfg,'summaries':meta,'examples':cases,'rules':rules,'timelines':timelines},ensure_ascii=False,indent=2),encoding='utf-8')
p=base/'TechApple.html';a=BeautifulSoup(p.read_text(encoding='utf-8'),'html.parser')
for n in range(1,7):
 filename={1:concept[0],2:'screen-identify-frame.webp',3:concept[1],4:concept[2],5:concept[3],6:'admin-progress-masked.webp'}[n]
 cap='概念圖 · AI生成，非實際操作照片' if n in [1,3,4,5] else '正式畫面 · 2026/12/03'
 for holder in [a.select_one(f'[data-apple-panel="{n}"]'),a.select_one(f'[data-apple-stage="{n}"] .apple-mobile-visual')]:
  for old in holder.select('.reader-stage-picture'):old.decompose()
  holder.insert(0,BeautifulSoup(f'<figure class="reader-stage-picture"><img loading="lazy" src="https://lee200202.github.io/Stock/assets/tech-book/{filename}" alt="{cap}"><figcaption>{cap}</figcaption></figure>','html.parser').figure)
 if n==2:
  for link in a.select('[data-apple-stage="2"] [data-apple-source]'):link['href']='#tech-ch-25'
hero=a.select_one('.apple-hero');
if not hero.select('[data-reader-book]'):hero.append(BeautifulSoup('<a class="pill-btn" href="#tech-ch-01" data-reader-book>閱讀完整25章手冊</a>','html.parser'))
p.write_text(str(a),encoding='utf-8');print('Prepared 25 chapter summaries, image provenance and four kinds of local interaction')

# Keep the verified capture selection and captions when regenerating summaries.
media_path=ROOT/"docs/tech-reader-media-20261203.json"
if media_path.exists():
 s=BeautifulSoup((base/"Tech.html").read_text(encoding="utf-8"),"html.parser")
 for number,markup in json.loads(media_path.read_text(encoding="utf-8")).items():
  s.select_one(f'[data-chapter="{number}"] .reader-figure').replace_with(BeautifulSoup(markup,"html.parser").figure)
 (base/"Tech.html").write_text(str(s),encoding="utf-8")
