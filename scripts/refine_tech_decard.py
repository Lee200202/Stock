"""Stage three (v239): layout data for the six frameless diagrams and the home chapter index.

Runs after refine_tech_semantics.py (called from refine_tech_reader.py). Idempotent: every pass
rewrites the same attributes and replaces its own generated markup. Examples are marked as
示意範例; nothing here claims a programme quote, a production run or a model result.
"""
from pathlib import Path
from bs4 import BeautifulSoup
import json

R = Path(__file__).resolve().parents[1]
B = R / 'public-site/gas-source'


def stage_of(n):
    return 1 if n <= 4 else 2 if n <= 8 or n == 25 else 3 if n <= 12 else 4 if n <= 14 else 5 if n <= 18 else 6


# Branch trees: the first node is the question; every other node carries the edge it hangs from.
EDGES = {
    4: ['是：仍在有效期', '否：已過期', '例外：來源失敗'],
    7: ['是：只讀公開資料', '否：要求改正式紀錄', '例外：交給程式守門'],
    9: ['是：名錄有這個名稱', '否：查已確認別名', '否：可能是一般詞', '通過：有股票語境', '結果：搜尋容錯'],
    13: ['第 1 票', '第 2 票', '第 3 票', '合併：一致或 2 比 1', '否：一票或分裂'],
    16: ['是：有本股原句', '否：只有名稱或條件', '衝突：來源互相矛盾'],
}
QUESTIONS = {4: '快取還能用嗎？', 7: '這個動作需要寫入嗎？', 9: '聽到的詞是股名嗎？', 13: '三輪判讀怎麼定案？', 16: '主張有本股依據嗎？'}

# Inline annotation cases. parts: [text, kind] with kind in stock/number/subject/claim/cut or ''.
INLINE = {
    5: {'title': '切點切換', 'cases': [
        {'label': '字數硬切', 'parts': [['「', ''], ['這檔', 'subject'], ['我上週買了。今天先賣', ''], ['切點', 'cut'], ['一半', 'number'], ['，剩下的續抱。」', '']],
         'verdict': '示意：字數一到就切，後段只剩「一半，剩下的續抱」，讀不出賣的是哪一檔。'},
        {'label': '句末切點（現行做法）', 'parts': [['「', ''], ['這檔', 'subject'], ['我上週買了。', ''], ['切點', 'cut'], ['今天先賣', ''], ['一半', 'number'], ['，剩下的續抱。」', '']],
         'verdict': '現行做法：累積約 7000 字後遇到句末標點才切，沒有標點時 9500 字硬上限保底（pipeline.py 的 split_transcript）。切開後仍要回原稿確認「這檔」指誰。'}]},
    10: {'title': '四碼數字拆解', 'cases': [
        {'label': '代號', 'parts': [['「', ''], ['2330', 'stock'], [' 在 900 以下才考慮，今天成交 1680 張。」', '']],
         'verdict': '2330 後面接股票語境，對回官方名錄才算代號（台積電）。'},
        {'label': '價位', 'parts': [['「2330 在 ', ''], ['900', 'number'], [' 以下才考慮，今天成交 1680 張。」', '']],
         'verdict': '900 接「以下才考慮」，主詞是同一檔，才是價位條件；不是成交價。'},
        {'label': '數量', 'parts': [['「2330 在 900 以下才考慮，今天成交 ', ''], ['1680 張', 'number'], ['。」', '']],
         'verdict': '1680 也是四碼，但後面接「張」，是成交量，不能當成代號或股價。'}]},
    12: {'title': '動作主詞', 'cases': [
        {'label': '外資賣', 'parts': [['「', ''], ['外資', 'subject'], ['今天賣超', ''], ['台積電', 'stock'], ['。」', '']],
         'verdict': '主詞是外資：外部籌碼動向，不是講者部位，不進持股。'},
        {'label': '觀眾問賣', 'parts': [['「', ''], ['觀眾', 'subject'], ['問：', ''], ['台積電', 'stock'], ['可以賣嗎？」', '']],
         'verdict': '主詞是提問的觀眾：問句不是操作，不記為賣出。'},
        {'label': '講者賣', 'parts': [['「', ''], ['我', 'subject'], ['今天把', ''], ['台積電', 'stock'], ['賣掉', ''], ['一半', 'number'], ['。」', '']],
         'verdict': '主詞是講者本人：才進入部位核對，並記為部分賣出。'}]},
    15: {'title': '改寫前後對照', 'cases': [
        {'label': '原稿', 'parts': [['「', ''], ['營收', 'subject'], ['比去年增加。」', '']],
         'verdict': '原稿只有營收事實，沒有說股價會怎樣。'},
        {'label': '改寫（擋下）', 'parts': [['「營收增加，', ''], ['因此股價一定上漲', 'claim'], ['。」', '']],
         'verdict': '因果關卡擋下：原稿沒有這個因果，「一定」也是新增的保證語氣。'},
        {'label': '可公開版本', 'parts': [['「講者提到', ''], ['營收', 'subject'], ['比去年增加，未說明對股價的影響。」', '']],
         'verdict': '只保留來源說過的事實與主詞，通過五道關卡後才公開。'}]},
    17: {'title': '時間方向', 'cases': [
        {'label': '過去買', 'parts': [['「這檔', ''], ['去年', 'subject'], ['買過。」', '']],
         'verdict': '回顧：時間在過去，不算當日買入。'},
        {'label': '如果買', 'parts': [['「', ''], ['如果', 'claim'], ['跌到 ', ''], ['900', 'number'], [' 才買。」', '']],
         'verdict': '條件句：條件還沒發生，不算成交。'},
        {'label': '今天買', 'parts': [['「我', ''], ['今天', 'subject'], ['買進這檔。」', '']],
         'verdict': '當日動作：再對照部位帳本，確認後才列為當日買入。'}]},
}

# Swimlanes: lanes by step key, plus the two modes the toggle switches between.
LANES = {
    8: {'lanes': [['答案隔離', ['blind', 'freeze']], ['A／B 成對比較', ['baseline', 'candidate']], ['未見回歸', ['holdout', 'regression']]],
        'modes': ['答案隔離', '答案外洩'],
        'notes': ['示意：兩個方案讀同一份固定輸入，人工答案只在評分時打開。', '示意：若新方案先看過答案，分數再高也不能算進步，這輪結果作廢。']},
    11: {'lanes': [['原句（逐字稿時間）', ['origin', 'lastclose', 'exact']], ['畫面（影片時間）', ['unique', 'second', 'isolate']]],
         'modes': ['同一時刻', '錯開 18 秒'],
         'notes': ['示意：原句與畫面在同一時段，仍要唯一候選才定案。', '示意：畫面晚 18 秒才出現代號，不能直接套到這句；回到前日收盤與唯一性核對，不足就待核。']},
    20: {'lanes': [['A 稿（執行中）', ['hash', 'cursor', 'same', 'resume']], ['B 稿（換稿後）', ['newsource', 'oldwrite']]],
         'modes': ['同一份原稿', '中途換稿'],
         'notes': ['示意：同一份原稿重送，指紋相同，從檢查點續跑。', '示意：A 執行中換成 B，A 的寫入因指紋不符被擋下，B 另起工單。']},
    25: {'lanes': [['逐字稿（片內時間）', ['source', 'transcript', 'align']], ['畫面（片內時間）', ['screen1', 'screen2', 'zoom', 'neighbor']]],
         'modes': ['同一支影片', '跨支影片'],
         'notes': ['示意：同一支影片內，片內時間相同才互相比對。', '示意：第二支直播的 11:27 是第二支的片內時間，不能套到第一支；先依影片識別分開，再依同日開播順序接起來。']},
}

LOOP_23 = [('發現', '從回報或稽核腳本找到可重現的問題。', '同一步驟能重現，不只是一句描述。'),
           ('定位', '找出是哪個檔案、規則或資料造成。', '原因落在具體位置。'),
           ('修正', '修改通用規則，不逐筆補丁。', '同類案例一起被修正。'),
           ('回歸', '跑契約檢查，再到正式網站讀回。', '檢查通過且正式畫面一致才結束。')]
LIMITS = {22: '終止條件：成功就停止；非暫時性錯誤或到達程式上限就轉待核，不無限重跑。此處不設定正式重試次數。',
          23: '終止條件：回歸通過且正式讀回一致才結束；沒通過就回到定位，不把待做寫成完成。'}
LAYER_STYLE = {3: 'stack', 6: 'capacity', 24: 'stack'}
LAYER_NOTES = {3: '結構示意：越上層越先讀；寬度只表示先後，不是實測檔案大小。',
               6: '結構示意：各段同寬，只表示組成；沒有日期與模型名稱的用量紀錄就不畫數字。',
               24: '三種責任分層：節目原話、AI 整理、人類把關，各自負責，不互相代替。'}

doc = BeautifulSoup((B / 'Tech.html').read_text(encoding='utf-8'), 'html.parser')
for ch in doc.select('[data-chapter]'):
    n = int(ch['data-chapter'])
    flow = ch.select_one('[data-tech-flow]')
    kind = flow['data-flow-layout']
    items = json.loads(flow['data-flow-steps'])
    for a in ['data-branch-question', 'data-inline-cases', 'data-lanes', 'data-layer-style', 'data-layer-note', 'data-loop-limit']:
        flow.attrs.pop(a, None)
    nodes = sorted(flow.select('[data-flow-index]'), key=lambda x: int(x['data-flow-index']))
    for node in nodes:
        node.attrs.pop('data-edge', None)
    if n == 23:
        for it, (label, op, done) in zip(items, LOOP_23):
            it.update(label=label, op=op, done=done)
        for node, it in zip(nodes, items):
            node.select_one('strong').string = it['label']
        flow['data-flow-steps'] = json.dumps(items, ensure_ascii=False)
    if kind == 'branch':
        flow['data-branch-question'] = QUESTIONS[n]
        for node, edge in zip(nodes[1:], EDGES[n]):
            node['data-edge'] = edge
    elif kind == 'inline':
        flow['data-inline-cases'] = json.dumps(INLINE[n], ensure_ascii=False)
    elif kind == 'lanes':
        keys = {it['key'] for it in items}
        cfg = LANES[n]
        assert sorted(k for _, ks in cfg['lanes'] for k in ks) == sorted(keys), (n, keys)
        flow['data-lanes'] = json.dumps(cfg, ensure_ascii=False)
    elif kind == 'layers':
        flow['data-layer-style'] = LAYER_STYLE[n]
        flow['data-layer-note'] = LAYER_NOTES[n]
    elif kind == 'loop':
        flow['data-loop-limit'] = LIMITS[n]
        for p in flow.select('.semantic-limit'):
            p.string = LIMITS[n]
(B / 'Tech.html').write_text(str(doc), encoding='utf-8')

# Home: every stage lists its own chapters as plain links (no cards); the reader resolves #tech-ch-NN.
titles = {int(ch['data-chapter']): ch.select_one('h2')['data-toc'] for ch in doc.select('[data-chapter]')}
home = BeautifulSoup((B / 'TechApple.html').read_text(encoding='utf-8'), 'html.parser')
for old in home.select('.apple-stage-chapters'):
    old.decompose()
for step in home.select('[data-apple-stage]'):
    s = int(step['data-apple-stage'])
    nums = [n for n in sorted(titles) if stage_of(n) == s]
    links = ''.join(f'<li><a href="#tech-ch-{n:02d}" data-home-chapter="{n}"><span>{n:02d}</span>{titles[n]}</a></li>' for n in nums)
    nav = BeautifulSoup(f'<nav class="apple-stage-chapters" aria-label="第 {s} 階段的手冊章節"><p>本階段章節</p><ol>{links}</ol></nav>', 'html.parser')
    step.find('h2').insert_after(nav)
(B / 'TechApple.html').write_text(str(home), encoding='utf-8')
print('Decard layout data: 5 branch trees, 5 inline cases, 4 swimlanes, 3 layer bars, 2 bounded loops; home chapter links:',
      len(home.select('[data-home-chapter]')))
