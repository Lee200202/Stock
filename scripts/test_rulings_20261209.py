"""2026/12/09 管理者：對照一六八理財網張震專欄後裁示的四項撰寫邊界。

背景：11/24–12/09 有 9 天對照每日流程日誌，168 有、我方沒有的 65 檔中 28 檔逐字稿有講卻被排除、2 檔被關卡擋下；
①③沒寫的族群有 29 個，其中 21 個逐字稿確實有講。12/09「台塑台化草完了，你們自己要小心」——台塑拿到兩張觀望不碰的有效票定案，
台化三份問卷兩份無效、一份觀望不碰，因缺答變「待確認」不公開：同一個述語，一檔公開一檔不公開。

裁示（管理者在選項中各選推薦）：
1. ①盤勢固定一點族群輪動（kind=flow），原稿有講才寫；
2. 一句帶過但有方向就列個股，說明可短；
3. 講者對整個族群下結論時，被點名的成員全列，說明寫族群理由；只說法人或 ETF 在買賣不列；
4. 只在畫面上的股票由畫面辨識補、核價才列（本檔不測，程式另案）。
同一句並列、共用述語的股名共用一個裁決（share_parallel_verdicts）。本檔只測程式契約與提示詞條款，不呼叫模型。
"""
import contextlib
import re
import io
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline'))
os.environ.setdefault('SPREADSHEET_ID', 'offline')
os.environ.setdefault('GEMINI_API_KEY', 'offline')
with contextlib.redirect_stdout(io.StringIO()):
    import pipeline as p  # noqa: E402

# 12/09 原稿原句（ASR 把「炒」聽成「草」）
PLASTICS_1209 = ('我已經找出來金融股跌完下一個換塑化股。台塑台化草完了，啊你們自己要小心，啊這樣就好。'
                 '其他我不多說，我也沒有台塑了，我也沒有台化了。')


def entry(name, tier, cls, votes):
    return {'name': name, 'tier': tier, 'cls': cls, 'votes': votes, 'basis': '', 'current': 'watch_avoid',
            '_names': [name]}


def run(verdicts, transcript):
    with contextlib.redirect_stdout(io.StringIO()):
        return p.share_parallel_verdicts(verdicts, transcript)


class ParallelVerdict(unittest.TestCase):
    def test_parallel_name_with_one_agreeing_vote_shares_settled_verdict(self):
        v = {'1301': entry('台塑', '裁決', 'watch_avoid', ['watch_avoid', '', 'watch_avoid']),
             '1326': entry('台化', '未定', 'uncertain', ['', '', 'watch_avoid'])}
        self.assertEqual(run(v, PLASTICS_1209), 1)
        self.assertEqual(v['1326']['cls'], 'watch_avoid')
        self.assertEqual(v['1326']['tier'], '裁決')
        self.assertIn('並列', v['1326']['basis'])

    def test_dissenting_vote_blocks_sharing(self):
        v = {'1301': entry('台塑', '裁決', 'watch_avoid', ['watch_avoid', 'watch_avoid']),
             '1326': entry('台化', '未定', 'uncertain', ['watch_watch', 'watch_avoid', ''])}
        self.assertEqual(run(v, PLASTICS_1209), 0)
        self.assertEqual(v['1326']['cls'], 'uncertain')

    def test_no_usable_vote_is_not_agreement(self):
        v = {'1301': entry('台塑', '裁決', 'watch_avoid', ['watch_avoid', 'watch_avoid']),
             '1326': entry('台化', '未定', 'uncertain', ['', '', ''])}
        self.assertEqual(run(v, PLASTICS_1209), 0)

    def test_names_in_different_sentences_do_not_share(self):
        text = '台塑炒完了，你們自己要小心。我們再看下一段。台化今天也有在動。'
        v = {'1301': entry('台塑', '裁決', 'watch_avoid', ['watch_avoid', 'watch_avoid']),
             '1326': entry('台化', '未定', 'uncertain', ['', 'watch_avoid', ''])}
        self.assertEqual(run(v, text), 0)

    def test_trades_are_never_shared(self):
        v = {'1301': entry('台塑', '裁決', 'buy', ['buy', 'buy']),
             '1326': entry('台化', '未定', 'uncertain', ['buy', '', ''])}
        self.assertEqual(run(v, PLASTICS_1209), 0)

    def test_separator_words_count_as_parallel(self):
        text = '甲公司、乙公司炒完了，不要追。'
        v = {'1': entry('甲公司', '裁決', 'watch_avoid', ['watch_avoid', 'watch_avoid']),
             '2': entry('乙公司', '未定', 'ignored', ['watch_avoid', '', 'history'])}
        # 有一票是回顧：有效票不全同，不共用
        self.assertEqual(run(v, text), 0)
        v['2']['votes'] = ['watch_avoid', '', '']
        self.assertEqual(run(v, text), 1)


class TwoCharIdentity(unittest.TestCase):
    # 12/04 原稿原句（華城 1519）
    HUACHENG_1204 = '給你看這一隻。有沒有？這一波漲最兇的是華城耶，啊還沒到啊，對不對？'

    def test_biggest_mover_context_confirms_stock(self):
        self.assertTrue(p._weak_name_explicitly_stock('華城', '1519', self.HUACHENG_1204))

    def test_called_a_strong_or_hot_stock_confirms_stock(self):
        self.assertTrue(p._weak_name_explicitly_stock('富喬', '1815', '有沒有跌停？前陣子，富喬是不是強勢股？絕對沒錯吧。'))
        self.assertFalse(p._weak_name_explicitly_stock('世界', '5347', '全世界是不是都在等利率？這個才是重點。'))

    def test_plain_mention_still_needs_context(self):
        self.assertFalse(p._weak_name_explicitly_stock('華城', '1519', '我們去華城那邊走走，天氣很好。'))


class SubjectBinding(unittest.TestCase):
    """2026/12/09 唯讀重播找到的三個主體錯誤；句子都是當天原稿。"""
    LIST = '奧穩力呀，我台積電、鴻海、聯發科、台達電、日月光我都分析了。那你這五隻不就要全買。我們的會員有什麼？來，我最近一個月，好來，先看我。'
    REVEAL = ('我最近一個月是不是只叫會員買這一支股票？會員都知道嘛。對不對？昨天是不是漲 31 塊？兩天漲 60，是不是連兩紅？'
              '股票這邊打底一個半月，所以你看它是不是漲？你最近一個月唯一買它的就是它，唯一買的就是亞德客。')
    QUOTE = '我最近一個月是不是只叫會員買這一支股票？會員都知道嘛。對不對？昨天是不是漲31塊？'
    PARALLEL = '籌碼很安定。啊緊碩星星，南電，國具，這改裝波龍五，啊裝波龍五，他就要把你搖出去。所以你的股票到底籌碼有沒有沉澱，這個東西是最重點。'

    def answer(self, quote, source=''):
        return {'quotes': {'stance': [quote]}, '_verified_quote_sources': {'stance': [source or quote]}}

    def test_official_suffix_is_not_spoken(self):
        hay = '唯一買的就是亞德客。' * 60
        self.assertTrue(p._in_transcript('亞德客-KY', hay))
        self.assertTrue(p._sounds_in_transcript('亞德客-KY', '連漲兩天的雅德克，這個東西為什麼'))
        self.assertFalse(p._in_transcript('位速-KY', hay))
        with contextlib.redirect_stdout(io.StringIO()):
            out = p.verify_names({'holdings': [{'name': '亞德客-KY', 'code': '1590'}, {'name': '位速', 'code': '3508'}]}, hay)
        self.assertEqual([r['name'] for r in out['holdings']], ['亞德客-KY'])

    def test_quote_revealed_as_another_stock_is_not_a_vote(self):
        got = p.stance_revealed_as_other(self.answer(self.QUOTE), {'日月光', '3711'}, self.LIST + self.REVEAL, {'亞德客-KY', '台積電'})
        self.assertEqual(got, '亞德客')

    def test_the_revealed_stock_keeps_its_own_lead(self):
        self.assertEqual(p.stance_revealed_as_other(self.answer(self.QUOTE), {'亞德客-KY', '1590'}, self.LIST + self.REVEAL, {'日月光'}), '')

    def test_quote_or_source_naming_the_stock_is_kept(self):
        quote = '日月光底部差不多了，出去了。'
        self.assertEqual(p.stance_revealed_as_other(self.answer(quote), {'日月光'}, quote + self.REVEAL, {'亞德客'}), '')
        self.assertEqual(p.stance_revealed_as_other(self.answer('底部差不多了，出去了。', quote), {'日月光'}, quote + self.REVEAL, {'亞德客'}), '')

    def test_no_reveal_means_no_judgement(self):
        text = '日月光看一下。這個底部差不多了，可以留意。再來大盤。'
        self.assertEqual(p.stance_revealed_as_other(self.answer('這個底部差不多了，可以留意。'), {'日月光'}, text, {'亞德客'}), '')

    def conflict(self, current='ignored', other='watch_avoid', quote='國具，這改裝波龍五，啊裝波龍五，他就要把你搖出去。'):
        mine = dict(entry('國具', '裁決', 'watch_watch', ['watch_watch', 'watch_watch']), current=current,
                    answer={'watch_watch': {'answer': self.answer(quote)}})
        v = {'8046': entry('南電', '裁決', other, [other, other]), '2327': mine}
        with contextlib.redirect_stdout(io.StringIO()):
            p.hold_parallel_conflicts(v, self.PARALLEL)
        return v

    def test_parallel_opposite_direction_is_held(self):
        v = self.conflict()
        self.assertEqual((v['2327']['cls'], v['2327']['tier'], v['2327']['hidden_base']), ('uncertain', '未定', True))
        self.assertEqual(v['8046']['cls'], 'watch_avoid')

    def test_same_direction_listed_row_or_other_evidence_is_untouched(self):
        self.assertEqual(self.conflict(other='watch_watch')['2327']['cls'], 'watch_watch')
        self.assertEqual(self.conflict(current='watch_watch')['2327']['cls'], 'watch_watch')
        self.assertEqual(self.conflict(quote='另一段講到它回到年線可以開始注意了')['2327']['cls'], 'watch_watch')


class ChartState(unittest.TestCase):
    """語氣欄答中性時，由事實題決定方向；原句與答案型態取自 2026/12/09 唯讀重播。"""
    BASE = '台達電看完就想到光寶科嘛。啊光寶科不是也是在頭肩底？所以，有沒有發現每一隻股票都在都在打底等待。'
    CAP = '世芯-KY有沒有被壓在4,400塊？我就說它一定會在4,400塊被壓住，因為是前高壓力區'
    SOLD = '世芯-KY我們上上次賣的賣點是4,400塊。'

    def vote(self, name, raw, **kw):
        a = dict(about_itself=True, independent_analysis=True, content_role='independent_analysis', buy_today=False,
                 sell_today=False, holding_now=False, past_trade=False, entry_for_new='none', now='none', tone='neutral',
                 holder_advice='none', selection_intent='neutral', forward_view='none', view_basis='speaker_judgment',
                 quotes={'stance': [], 'analysis': [raw], 'past_trade': []})
        a.update(kw)
        return p.verdict_class(a, p._ev_norm(raw + self.SOLD), [name])[0]

    def test_neutral_tone_follows_the_stated_position(self):
        self.assertEqual(self.vote('光寶科', self.BASE, chart_state='basing'), 'watch_watch')
        self.assertEqual(self.vote('光寶科', self.BASE, chart_state='basing', content_role='comparison_only',
                                   view_basis='example_only', independent_analysis=False), 'watch_watch')

    def test_capped_stock_is_not_only_a_recap(self):
        kw = dict(past_trade=True, content_role='historical_only',
                  quotes={'stance': [self.CAP], 'analysis': [], 'past_trade': [self.SOLD]})
        self.assertEqual(self.vote('世芯-KY', self.CAP, chart_state='capped', **kw), 'watch_avoid')
        self.assertEqual(self.vote('世芯-KY', self.CAP, chart_state='none', **kw), 'history')

    def test_without_the_fact_or_a_matching_own_quote_nothing_changes(self):
        self.assertEqual(self.vote('光寶科', self.BASE), 'ignored')
        self.assertEqual(self.vote('光寶科', self.BASE, chart_state='none'), 'ignored')
        self.assertEqual(self.vote('光寶科', '光寶科今天漲了三塊，外資也有買。', chart_state='basing'), 'ignored')
        self.assertEqual(p.chart_state_direction({'chart_state': 'basing'}, ['每一隻股票都在打底等待。'], ['光寶科']), '')

    def test_schema_asks_the_fact(self):
        props = p.verdict_response_schema()['properties']['verdicts']['items']['properties']
        self.assertEqual(props['chart_state']['enum'], ['none', 'basing', 'capped', 'overdone'])
        self.assertIn('chart_state是講者說本股現在走到哪裡，只答事實', p.ADJUDICATE_SYSTEM)


class NoteDisclosure(unittest.TestCase):
    def tidy(self, name, text, cat='watch_avoid'):
        field = 'note' if cat == 'holdings' else 'reason'
        return p.tidy_public_notes(None, {cat: [{'name': name, 'code': '1', field: text}]}, '2026/12/09')[cat][0][field]

    def test_own_lack_of_position_is_not_written(self):
        self.assertEqual(self.tidy('台化', '金融股跌完後下一個換塑化股。我也沒有台化了。'), '金融股跌完後下一個換塑化股。')
        self.assertEqual(self.tidy('台塑', '台塑後續需自行小心，主持人已無持有台塑。'), '台塑後續需自行小心。')

    def test_subjectless_disclosure_from_the_single_recheck(self):
        self.assertEqual(self.tidy('台塑', '台塑後續走勢需特別小心留意，目前並未持有相關標的。'), '台塑後續走勢需特別小心留意。')
        self.assertEqual(self.tidy('台塑', '台塑炒完了。台塑目前並未持有相關標的。'), '台塑炒完了。')
        self.assertEqual(self.tidy('台塑', '炒完了要小心，未持有者不要追。'), '炒完了要小心，未持有者不要追。')

    def test_judgements_and_lone_sentences_stay(self):
        for text in ('我不會買台塑，等回穩再說。', '沒有跌破季線，可以留意。', '我也沒有台化了。', '手中沒有台化的人不要追。'):
            self.assertEqual(self.tidy('台化', text), text)


class ForeignNamesake(unittest.TestCase):
    KOREA = '那韓國股市也是一樣，ETF猛追三星海力士，追追追追到高點，哇，整個崩下來。'

    def test_korean_company_is_not_the_taiwan_namesake(self):
        self.assertTrue(p._only_ordinary_word('三星', '5007', self.KOREA))

    def test_one_domestic_mention_or_one_condition_keeps_the_stock(self):
        self.assertFalse(p._only_ordinary_word('三星', '5007', self.KOREA + '再來看5007三星，今天創新高。'))
        self.assertFalse(p._only_ordinary_word('鴻海', '2317', '輝達、鴻海都在漲，這個你要注意。'))
        self.assertFalse(p._only_ordinary_word('鴻海', '2317', '美股昨天大跌，鴻海今天也跌，不要追。'))


class PromptClauses(unittest.TestCase):
    def test_market_prompt_has_sector_rotation(self):
        self.assertIn('族群輪動也是盤勢', p.POLICY + getattr(p, 'EXTRACT_SYSTEM', ''))

    def test_extract_rule_one_line_direction_and_group_members(self):
        self.assertIn('七之一、一句帶過但有方向的本股判斷也要收', p.POLICY + getattr(p, 'EXTRACT_SYSTEM', ''))

    def test_single_recheck_follows_the_same_rulings(self):
        self.assertIn('note 先寫族群結論、再寫本股', p.EXCLUDED_REVIEW_SYSTEM)
        self.assertIn('講者自己有沒有持有', p.EXCLUDED_REVIEW_SYSTEM)

    def test_questionnaire_rulings(self):
        self.assertIn('2026/12/09 管理者裁示（通用）', p.ADJUDICATE_SYSTEM)
        self.assertIn('只說法人或ETF在買賣這些成員、沒有下結論，仍是price_move_only', p.ADJUDICATE_SYSTEM)

    def test_prompt_rules_carry_no_stock_names(self):
        i = p.POLICY.find('七之一')
        clause = p.POLICY[i:p.POLICY.find('八之一', i)]
        for name in ('台塑', '台化', '光寶科', '大銀微', '台達電'):
            self.assertNotIn(name, clause)

    def test_verdict_version_bumped(self):
        # 2026/12/11 管理者授權：改成「至少 v53」（同 test_rulings_20261207 的寫法），之後升版不必再改這裡
        m = re.match(r'v(\d+)-(\d{8})', p.VERDICT_VERSION)
        self.assertTrue(m and int(m.group(1)) >= 53 and m.group(2) >= '20261209', p.VERDICT_VERSION)


if __name__ == '__main__':
    unittest.main()
