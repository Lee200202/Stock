from pathlib import Path
from bs4 import BeautifulSoup
from html import escape
import json
# 教學步驟：只描述現行資料與核對原則，不會從示意控制項啟動正式工作。
raw='''
source|公開來源|先確認影片或文件的公開來源與網址。|能回到原始內容，不只剩摘要。|file
date|來源日期|比對發布日期與要整理的交易日。|內容歸屬同一天，沒有跨日挪用。|clock
segments|同日分段|檢查同一天是否有多支中斷後續播的影片。|同日各段都有來源識別。|split
origin|保留原稿|原始逐字稿與後續整理分開保存。|能回查未經改寫的句子。|archive
hash|原稿指紋|以來源及原稿指紋辨認同稿與新稿。|重送能辨認，換稿能區分。|shield
load|讀取資料|先取需要的索引與摘要，再讀完整內容。|本次查詢取得對應範圍。|file
transcript|聲音轉稿|由公開影片取得帶時間位置的逐字稿。|段落能對回影片來源。|wave
screen1|第一輪畫面|從整段影片讀取可見的名稱、代號與時間。|候選附有畫面時間依據。|eye
screen2|第二輪畫面|再讀同一來源，與第一輪觀測比對。|相同與不一致的觀測可區分。|eye
pair|交叉配對|比對兩輪觀測的名稱、代號與時刻。|已配對與未配對時刻分開。|link
zoom|前後重讀|未配對的時刻，前後約十秒重新讀取。|短片段補到足夠畫面依據。|search
neighbor|鄰近檢查|檢查八秒鄰近觀測，避免借用前一檔代號。|鄰近股名衝突留下待查原因。|shield
align|時間對齊|把畫面候選對回同時段逐字稿。|圖卡與說話段落有對應位置。|link
stock|確認本股|先確定句子正在談哪一家公司。|證據屬於本股，沒有串到別檔。|person
official|官方名稱|將候選股名、代號與官方清單核對。|名稱與代號指向同一家公司。|book
alias|已知別名|只使用已確認的同音字與常見誤字對照。|有對照依據，不憑字形亂補。|link
boundary|詞界檢查|檢查前後文是股名，還是一般日常用詞。|句子的詞界與公司身分相容。|shield
number|數字片段|先保留數字出現的完整句子。|數字的前後語境仍可閱讀。|file
unit|數字單位|分清元、張、點、倍與日期。|數量不會被直接當成股價。|split
price|價位歸屬|核對價位的公司、日期與用途。|價位有本股依據，不借用別檔。|chart
subject|動作主詞|辨認講者、法人、主力或一般投資人。|知道誰在做這個動作。|person
time|當下或回顧|區分今天、過去紀錄與未來假設。|歷史獲利不會被當成今天買入。|clock
condition|條件語句|把尚未發生的條件與已發生的動作分開。|條件沒有被改寫成成交事實。|split
position|部位帳本|對照原有持有與同日進出場紀錄。|動作前後的部位關係可回查。|archive
notice|當日操作|對照當日通知與其發生時間。|操作日期與來源保留，原文不挪用。|clock
priority|來源順序|按日期與證據用途核對不同通道。|來源互相衝突時留下判斷依據。|split
first|第一輪語意|以原句與本股證據回答語意問卷。|判斷與依據能逐項對帳。|book
second|第二輪語意|再做一次獨立判讀，不把前輪結論當答案。|可看見同意與分歧的位置。|book
third|第三輪語意|用第三輪核對爭議語意與證據。|三輪結果可分開檢查。|book
votes|核對票型|比較判斷結果，仍以來源證據為準。|多數與分裂票型有不同去向。|split
isolate|不足待核|缺證據或互相矛盾的內容先隔離。|沒有硬湊結論，留下待核原因。|shield
fact|鎖定事實|先列出原稿確實說過的事實。|公開主張能指回原句。|file
cause|核對因果|跨段合併時檢查因果是否真的成立。|沒有新增來源未說的關係。|link
numsubject|數字主詞|將數字、公司與日期一起核對。|沒有把另一股的數字搬過來。|chart
boilerplate|刪除套話|移除無來源的推論、重複結語與套話。|留下有依據的必要資訊。|file
public|公開邊界|區分公開說明與後台私人原文。|公開頁不帶出訂閱個資與私人內容。|shield
write|程式寫入|通過核對後，由程式更新對應資料。|寫入範圍與來源可以核對。|archive
readback|正式讀回|重新讀取實際儲存與發布的結果。|看到的是實際結果，不只成功訊息。|check
schema|格式檢查|核對必要欄位、日期、代號與輸出格式。|輸出符合程式可處理的契約。|check
query|股票查詢|用公司名稱、代號或已知誤字查詢。|抵達對應股票，沒有認錯公司。|search
summary|先讀摘要|先看日期、分類與當天整理。|知道內容屬於哪一天。|book
reason|展開理由|需要時展開完整說明與來源。|能查到支撐分類的內容。|file
history|跨日回查|按日期查看前後變化與回合。|今天與過去的立場能分開看。|clock
limit|說明限制|辨認示意、單次樣本與正式資料的差別。|不把一次成功說成全面保證。|shield
index|索引定位|先以日期與股票索引縮小讀取範圍。|不用每次讀完整歷史。|search
snapshot|共用快照|可用時讀取已整理的共同摘要。|重複讀取不必重做整份計算。|archive
cache|有效快取|核對快取是否仍屬於有效時間與範圍。|過期資料不冒充最新資料。|clock
lazy|按需歷史|使用者展開歷史時，再載入對應資料。|首屏與完整歷史分開處理。|book
fallback|來源備援|主要來源暫時不可用時，使用可核對的備援。|缺值與延遲仍清楚標示。|split
stamp|標示時間|顯示資料核對時間與盤中／收盤狀態。|讀者知道目前看到哪個時點。|clock
token|辨認單位|區分文字字數、token 與模型容量。|不同單位沒有直接混算。|split
rules|規則輸入|把本次需要的系統規則納入請求。|本輪依據與限制清楚。|book
tools|工具結果|程式取得資料後，再交給模型判讀。|模型與工具的責任分開。|tool
reserve|保留輸出|為本次回覆與必要輸出留下容量。|不是把所有空間都塞滿輸入。|archive
capacity|單次容量|按單次請求核對模型可容納的內容。|單次輸入未被當成全天總量。|chart
requests|累計呼叫|各次請求分開記錄，再看累計用量。|累計十九次不等於同時佔用。|clock
scope|限定範圍|把這次工作的來源、日期與工具權限說清楚。|工具只處理授權範圍。|shield
question|定義問題|先說明想修正哪一種錯誤。|評估有明確的問題與標準。|search
blind|獨立標準|先建立不依賴模型答案的核對依據。|人工答案與模型輸入分開。|shield
freeze|固定輸入|比較方案時使用相同來源與部位快照。|不是拿不同資料比較結果。|archive
baseline|原方案|保留原方案的成功、失敗與用量。|有可比對的基準。|chart
candidate|新方案|在相同資料與預算下測試修改。|改動影響可單獨觀察。|tool
holdout|未見案例|再以未輔助樣本檢查能否推廣。|沒有只背下已知答案。|book
regression|重要回歸|核對交易、身分與跨股證據等高風險案例。|改善不以重大錯誤交換。|check
release|版本交付|記錄程式版本、驗證範圍與剩餘限制。|已保存、已部署與已驗收分開。|archive
lastclose|前日收盤|只有原句提到前一交易日收盤價時才比對。|使用對應交易日的實際收盤。|chart
exact|精確比對|比對追蹤股票與原句中的收盤數字。|不是用相近價位猜股票。|search
unique|唯一候選|確認符合條件的股票只有一檔。|同價多檔時保留待核。|shield
partial|部分或全部|對照原句是在減碼，還是全數賣出。|部分賣出不會清掉整個回合。|split
remaining|剩餘部位|把已賣部分與仍持有部分分開。|沒有憑空新增或刪除持股。|archive
entry|本回合進場|核對回合開始與實際進場日期。|提到日與成交日有區分。|clock
cost|進場成本|依可核對來源與既有取價規則確認成本。|人工修正與系統取價可區分。|chart
adds|分批買進|保留本回合每次買進的日期與價位。|多次買進沒有只剩第一筆。|archive
current|有效行情|核對目前成交價或盤後收盤價。|過期報價不裝作即時價。|chart
exit|出場條件|核對明講賣出、轉觀望與設定期限。|出場原因與日期可以回查。|split
returns|回合報酬|沿用分批與部分賣出的既有演算。|卡片、摘要與回合資料相容。|chart
performance|歷史重算|設定或資料修正後，更新受影響的歷史績效。|變更後的歷史已重新讀回。|chart
cursor|保存檢查點|保存來源、工單與已完成步驟。|接續時知道從哪一步開始。|archive
same|辨認同稿|先確認是同一來源重送，還是新的原稿。|新稿不會沿用舊稿的完成狀態。|shield
newsource|換稿另計|新指紋使用對應的新工單與結果。|新舊資料不會混在同一輪。|split
oldwrite|擋住舊寫入|寫入前核對工單與目前來源是否仍一致。|過時工單不蓋回新內容。|shield
resume|未完成續跑|已完成步驟保留，只推進尚未完成的部分。|完成的工作不持續空轉。|tool
error|定位錯誤|先找出卡住的來源、步驟與原因。|錯誤不只剩一個失敗標籤。|search
temporary|分清故障|區分暫時忙碌、配額、資料缺漏與格式錯誤。|不同問題使用對應處理方式。|split
retry|延遲接續|暫時性錯誤留檢查點，隔一段時間重試。|重試有次數與等待邊界。|clock
rest|其餘繼續|可隔離的單筆問題，不阻斷其他有效內容。|待核列與可發布列分開。|check
events|公司事件|核對減資、面額變更與除權息資料。|還原選項與價格用途一致。|chart
diff|前後差異|記錄原判、修改結果與對應來源。|知道改了哪一項與為什麼。|split
manual|人工修正|辨認管理者修正與系統原判。|重算不無聲覆蓋人工依據。|person
issue|問題類型|先分清內容、行情、通知或操作問題。|查詢走向對應章節與狀態。|search
assist|AI 協助整理|由模型讀取已提供的原稿，協助整理重點與分類。|輸入來源與模型回答可分開核對。|book
info|資訊核對|將整理內容對回公開原句，分清原始事實與工具推論。|每個主張都有可回查的依據。|check
reading|閱讀工具|用分類、日期、搜尋與回合整理資料。|工具幫助回查，沒有取代原始來源。|book
'''
steps={}
for row in raw.strip().splitlines():
 k,label,op,done,icon=row.split('|');steps[k]={'label':label,'op':op,'done':done,'icon':icon}
flows={
 'tech-start':'source date query summary reason origin history limit',
 'tech-overview':'source segments hash transcript align first public readback',
 'tech-volume':'index snapshot cache load lazy write readback stamp',
 'tech-loading':'query cache index snapshot lazy fallback stamp readback',
 'tech-agent':'question scope tools rules first schema write readback',
 'tech-context':'token origin rules tools reserve capacity requests limit',
 'tech-harness':'question scope tools origin first schema write readback',
 'tech-quality-loop':'question blind freeze baseline candidate holdout regression release',
 'tech-names':'origin query official alias boundary stock schema reading',
 'tech-number':'origin number unit stock time price official isolate',
 'tech-unnamed':'origin stock lastclose position exact unique second isolate',
 'tech-subject':'origin stock subject notice time condition partial first',
 'tech-verdict':'origin priority first second third votes isolate readback',
 'tech-source-priority':'notice date origin transcript position stock public readback',
 'tech-public-notes':'origin fact cause numsubject boilerplate public isolate readback',
 'tech-claim-verification':'origin fact stock time price numsubject cause isolate',
 'tech-trade-boundaries':'origin stock partial time condition remaining cost readback',
 'tech-release-evidence':'freeze cache baseline candidate regression holdout limit release',
 'tech-review-records':'date hash origin first diff manual write readback',
 'tech-transcript-progress':'source hash cursor same newsource oldwrite resume readback',
 'tech-hold':'entry cost adds partial current exit returns performance',
 'tech-failure':'error temporary origin cursor retry isolate rest readback',
 'tech-faq':'issue date query stamp origin reading error limit',
 'tech-author':'source date origin assist info reading reason limit',
 'main-1':'source date segments transcript origin hash same resume',
 'main-2':'source transcript screen1 screen2 pair zoom neighbor align',
 'main-3':'origin official alias boundary number unit subject stock',
 'main-4':'notice position priority first second third votes isolate',
 'main-5':'origin fact cause numsubject boilerplate public isolate readback',
 'main-6':'cursor resume snapshot current events entry returns performance'}
paths={
'file':'M6 3h8l4 4v14H6z M14 3v5h5 M9 12h6 M9 16h6',
'clock':'M12 3a9 9 0 1 0 0 18a9 9 0 0 0 0-18 M12 7v6l4 2',
'split':'M5 4v16 M5 12h7 M12 12l6-7 M12 12l6 7 M14 5h4v4 M14 19h4v-4',
'archive':'M4 7h16v14H4z M3 3h18v4H3z M9 11h6',
'shield':'M12 2l8 4v6c0 5-8 10-8 10S4 17 4 12V6z M8 12l3 3 5-6',
'eye':'M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12 M12 9a3 3 0 1 0 0 6a3 3 0 0 0 0-6',
'link':'M9 15l6-6 M8 9l-3 3a4 4 0 0 0 6 6l3-3 M10 9l3-3a4 4 0 0 1 6 6l-3 3',
'search':'M10 3a7 7 0 1 0 0 14a7 7 0 0 0 0-14 M15 15l6 6',
'person':'M12 3a4 4 0 1 0 0 8a4 4 0 0 0 0-8 M4 21v-3c0-5 16-5 16 0v3',
'book':'M12 5C7 1 2 4 2 4v16s5-3 10 1c5-4 10-1 10-1V4s-5-3-10 1z M12 5v16',
'chart':'M3 3v18h18 M6 15l4-6 4 3 6-8',
'check':'M3 12l6 6L21 5',
'wave':'M3 10v4 M7 6v12 M12 2v20 M17 6v12 M21 10v4',
 'tool':'M5 4l5 5-2 2-5-5 M8 11l10 10 3-3-10-10 M14 3l7 7'}
flows['tech-screen-cloud']='source segments transcript screen1 screen2 zoom neighbor align'

def icon(kind):return f'<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="{paths[kind]}"/></svg>'
def render(key,title):
 items=[dict(steps[k],key=k) for k in flows[key].split()];assert len(items)==8
 data=escape(json.dumps(items,ensure_ascii=False),quote=True)
 heading='八步流程演示' if key.startswith('main-') else title+' · 八步流程'
 h=f'<figure class="book-stage tech-detail-flow" data-tech-flow="{key}" data-flow-steps="{data}" aria-label="{escape(title)}的八步流程演示"><figcaption><b>{escape(heading)}</b><span class="flow-intro">點選節點，看做法與完成條件。</span></figcaption><div class="flow-map" role="group" aria-label="選擇流程步驟">'
 for i,it in enumerate(items):h+=f'<button type="button" class="flow-node" data-flow-index="{i}" aria-current="{"step" if i==0 else "false"}"><span class="flow-num">{i+1:02}{' · 判定' if it['key'] in ['votes','isolate','condition','same','exit','unique','temporary'] else ''}</span>{icon(it["icon"])}<strong>{it["label"]}</strong><svg class="flow-connector" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor"><path d="M2 12h18M15 6l6 6-6 6"/></svg></button>'
 h+=f'</div><div class="flow-detail" aria-live="off"><strong class="flow-current-title">01 · {items[0]["label"]}</strong><p class="flow-operation">{items[0]["op"]}</p><p class="flow-done"><span>完成條件</span> {items[0]["done"]}</p></div><div class="flow-toolbar" role="group" aria-label="流程演示控制"><span class="flow-position">1 / 8</span><button type="button" data-flow-prev aria-label="上一步">上一步</button><button type="button" data-flow-next aria-label="下一步">下一步</button><button type="button" data-flow-play aria-pressed="false">播放</button><button type="button" data-flow-replay>重播</button></div></figure>'
 return BeautifulSoup(h,'html.parser').figure
ROOT=Path(__file__).resolve().parents[1];root=ROOT/'public-site/gas-source';p=root/'Tech.html';s=BeautifulSoup(p.read_text(encoding='utf-8'),'html.parser')
for ch in s.select('[data-chapter]'):
 key=ch['id'];title=ch.select_one('h2').get_text(' ',strip=True);old=ch.select_one('figure.book-stage');new=render(key,title)
 if old:
  assert not old.select('[data-content-id]'),key
  old.replace_with(new)
 else:ch.select_one('header.book-heading').insert_after(new)
p.write_text(str(s),encoding='utf-8')
p=root/'TechApple.html';s=BeautifulSoup(p.read_text(encoding='utf-8'),'html.parser')
for i in range(1,7):
 title=s.select_one(f'[data-apple-stage="{i}"] h2').get_text(' ',strip=True)
 
 old=s.select_one(f'[data-apple-panel="{i}"]');old.clear();old.append(render('main-'+str(i),title));
 mobile=s.select_one(f'[data-apple-stage="{i}"] .apple-mobile-visual');mobile.clear();mobile.append(render('main-'+str(i),title))
p.write_text(str(s),encoding='utf-8')
# 新流程由自己的控制器管理，不讓舊版 SVG 動畫控制器誤認為舊圖解。
p=root/'StoryDesign.html';s=p.read_text(encoding='utf-8');a="ch.querySelectorAll('.book-stage').forEach(function(el){var svg=";b="ch.querySelectorAll('.book-stage').forEach(function(el){if(el.hasAttribute('data-tech-flow'))return;var svg=";assert a in s or b in s;s=s.replace(a,b,1);p.write_text(s,encoding='utf-8')
(ROOT/'docs/tech-flow-spec-20261203.json').write_text(json.dumps({'steps':steps,'flows':{k:v.split() for k,v in flows.items()}},ensure_ascii=False,indent=2),encoding='utf-8')
print('Rebuilt 24 appendix diagrams and 6 main stages, each with 8 grounded steps')
