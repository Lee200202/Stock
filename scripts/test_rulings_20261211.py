"""2026/12/11 管理者同意週檢討 2026-12-11 的建議（裁示紀錄 12/11）：四條流程改動的離線契約。

Q1 乙：族群「不要碰／不能買」結論同一段的成員名單 → 問卷判陪襯時由程式列觀望不碰（group_conclusion_member，v54）。
Q2 甲：③教學點少於 90 字、原稿超過 5,000 字 → 短的點一起送一次補寫，核對通過且變長才取代（expand_short_lessons）。
Q3 甲：「新星／星星」＝欣興、「金碩」＝景碩，只在同一句有 ABF、載板、南電、景碩、欣興時套用（CONTEXT_CONFIRMED_ALIASES）。
Q4：紀錄上未出場的會員持股列，說明沒過核對時改用部位固定句照常公開，不整列隔離（quarantine_public_rows）。
原句取自 12/11、12/09、12/10 原稿；反例取自 09/30「4916新星科」、10/05「跟星星像不像」、10/14「新星KY」等。
"""
import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline'))
os.environ.setdefault('SPREADSHEET_ID', 'offline')
os.environ.setdefault('GEMINI_API_KEY', 'offline')
with contextlib.redirect_stdout(io.StringIO()):
    import pipeline as p  # noqa: E402

FILLER_A = '今天天氣不錯，大家早安。我們先看一下大盤。'
FILLER_B = '好，我們等一下再講下一段，先休息一下。'
CODES = {'2327': '國巨', '2492': '華新科', '6488': '環球晶', '5483': '中美晶', '3532': '台勝科', '8046': '南電',
         '3189': '景碩', '3037': '欣興', '2330': '台積電', '2308': '台達電', '4916': '事欣科', '2454': '聯發科'}

GROUP_1211 = ('我這幾天有沒有跟你們講五大族群，全部不准碰，我管你跌多少？五大族群，哪五大？跟著我唸。'
              '被動元件、ABF載板、金元圓、銅箔基板、光通訊。我有沒有講這五大族群我的會員都不會讓他有，對不對？'
              '我的會員沒有國巨、華新科、和生堂，我的會員沒有環球晶、金中美京、台勝科，我的會員沒有南電、星星、景碩。'
              '對不對？昨天我有沒有講五大族群，我叫你們記起來，這兩個月都不要去碰這五大族群。')
CODE_LIST_1211 = ('來。金元圓，6488環球晶，5483中美晶，3532台勝科，我有沒有跟你們講這一隻股票，200塊我都嫌他貴，有沒有？'
                  '來，光通訊，你來看，張震昨天講五大族群不能碰，光通訊，有沒有？')


def with_codes():
    stack = contextlib.ExitStack()
    stack.enter_context(mock.patch.object(p, '_CODE_MAP', CODES))
    p._DIRECTORY_NAME_CACHE.clear()
    return stack


class Q1_GroupConclusionMembers(unittest.TestCase):

    def check(self, name, code, text):
        with with_codes():
            p._DIRECTORY_NAME_CACHE.clear()
            return p.group_conclusion_member([name], code, FILLER_A + text + FILLER_B)

    def test_members_in_same_paragraph_listed(self):
        for name, code in (('國巨', '2327'), ('華新科', '2492'), ('環球晶', '6488'), ('台勝科', '3532'),
                           ('南電', '8046'), ('景碩', '3189')):
            with self.subTest(name=name):
                self.assertTrue(self.check(name, code, GROUP_1211))

    def test_code_prefixed_member_list(self):
        self.assertTrue(self.check('中美晶', '5483', CODE_LIST_1211))

    def test_member_list_without_group_conclusion_not_listed(self):
        # 10/08 第 2 條：只有「我的會員沒有X」、同段沒有族群結論，不列
        self.assertFalse(self.check('華新科', '2492', '我的會員沒有國巨、華新科，所以今天沒被跌到。'))

    def test_conclusion_far_away_not_listed(self):
        far = '五大族群全部不准碰。' + '大盤今天量縮，我們看一下其他的東西，' * 30 + '我的會員沒有國巨、華新科。'
        self.assertFalse(self.check('華新科', '2492', far))

    def test_buy_sentence_not_listed(self):
        text = '記憶體族群不要追。可以買台積電、台達電，這兩支在打底。'
        self.assertFalse(self.check('台達電', '2308', text))

    def test_single_mention_not_a_list(self):
        self.assertFalse(self.check('華新科', '2492', '五大族群不要碰。華新科今天跌停。'))

    def test_settle_hook_wired(self):
        src = (ROOT / 'pipeline' / 'pipeline.py').read_text(encoding='utf-8')
        self.assertIn("group_why = group_conclusion_member(item['_names'], code, transcript)", src)
        self.assertTrue(p.VERDICT_VERSION.startswith('v54-20261211'))


class Q3_ContextAliases(unittest.TestCase):

    def test_context_hit(self):
        flat = p.re.sub(r'\s', '', '我的會員沒有南電、星星、景碩。')
        self.assertTrue(p._context_alias_hit('星星', ['南電', '景碩'], flat))
        flat = '所以南電、新星、金碩，我的會員只要跟我講，老師，我想買，我都跟他講，你想找死，你就去買。'
        self.assertTrue(p._context_alias_hit('新星', ['南電', '金碩'], flat))

    def test_no_context_or_other_company(self):
        for text, heard in (('我現在手中，你看這一支股票跟星星像不像？', '星星'),
                            ('4916新星科，你有沒有看到？南電也是。', '新星'),
                            ('啊，來到4,400，我告訴你，我賣新星KY，ABF不要買。', '新星'),
                            ('星星融資維持率95%。', '星星')):
            with self.subTest(text=text):
                self.assertFalse(p._context_alias_hit(heard, ['南電', 'ABF', '景碩'], p.re.sub(r'\s', '', text)))

    def test_confirmed_names_only_in_context(self):
        with with_codes(), mock.patch.object(p, '_NAME_MEMO', []):
            got = p._confirmed_names_for('我的會員沒有南電、星星、景碩。')
            self.assertEqual(got.get('星星'), ('3037', '欣興'))
            got = p._confirmed_names_for('我現在手中，你看這一支股票跟星星像不像？')
            self.assertNotIn('星星', got)
            got = p._confirmed_names_for('三星、金碩、南電，每天賣南電幾千張出清了。')
            self.assertEqual(got.get('金碩'), ('3189', '景碩'))
            self.assertNotIn('三星', got)

    def test_sheet_manual_entry_wins(self):
        sheet = [{'heard': '星星', 'verdict': 'stock', 'real': '某公司', 'code': '2330', 'keys': [], 'source': '人工'}]
        with with_codes(), mock.patch.object(p, '_NAME_MEMO', sheet):
            entries = [e for e in p._manual_memo_entries() if e['heard'] == '星星']
            self.assertEqual([e['code'] for e in entries], ['2330'])

    def test_not_in_unconditional_table(self):
        for heard in ('新星', '星星', '金碩'):
            self.assertNotIn(heard, p.CONFIRMED_NAMES)


LESSON_SOURCE = ('今天教大家一個觀念，跌破季線之後反彈到季線，那個地方是賣點不是買點。' * 4
                 + '因為季線上面套牢的人很多，彈到那邊大家都想解套，所以一定有賣壓。' * 4
                 + '像聯發科今天就是彈到季線又下去，這種時候不要追進去。' * 4
                 + '大盤的部分，我們看量能，今天量縮。' * 500)


class Q2_ExpandShortLessons(unittest.TestCase):

    def setUp(self):
        self.segments = p.source_segments(LESSON_SOURCE)
        sid = next(k for k, v in self.segments.items() if '季線之後反彈到季線' in v['text'])
        self.sid = sid
        self.row = {'kind': 'view', 'text': '季線賣點：跌破季線反彈到季線是賣點。', 'evidence_refs': [sid], '_evidence_verified': True}
        self.signals = {'market': [self.row]}

    def run_expand(self, reply_text, refs=None, source=LESSON_SOURCE):
        reply = json.dumps({'market': [{'id': 'L1', 'kind': 'view', 'text': reply_text,
                                        'evidence_refs': refs or [self.sid]}]}, ensure_ascii=False)
        with mock.patch.object(p, 'call_gemini', return_value=reply) as call, \
             mock.patch.object(p, 'budget_left', return_value=1000), \
             mock.patch.object(p, 'GEMINI_KEYS', ['offline']), \
             mock.patch.object(p, 'assessment_batches', return_value=[self.segments]), \
             mock.patch.dict(p._QUOTA_STOP, {}, clear=True), \
             contextlib.redirect_stdout(io.StringIO()):
            p.expand_short_lessons(self.signals, source, '2026/12/11')
        return call

    def test_short_point_rewritten_when_verified_and_longer(self):
        longer = ('季線賣點：跌破季線之後反彈到季線，那個位置是賣點而不是買點。原因是季線上方套牢的人很多，股價彈到季線時大家都想解套，'
                  '自然形成賣壓。適用於手中持股已跌破季線的人，反彈到季線先減碼。不要在反彈到季線時追進去。')
        call = self.run_expand(longer)
        self.assertEqual(call.call_count, 1)
        self.assertEqual(call.call_args.kwargs.get('tag'), 'lesson-expand')
        self.assertTrue(self.row.get('_lesson_expanded'))
        self.assertGreater(len(self.row['text']), 90)

    def test_unverifiable_number_rejected(self):
        call = self.run_expand('季線賣點：跌破季線反彈到季線是賣點，聯發科在4300元附近要賣，原因是套牢賣壓很重，持有者要減碼，不要追高買進，這個觀念很重要，請大家記住。')
        self.assertEqual(call.call_count, 1)
        self.assertFalse(self.row.get('_lesson_expanded'))
        self.assertEqual(self.row['text'], '季線賣點：跌破季線反彈到季線是賣點。')

    def test_no_call_when_source_short_or_points_long(self):
        call = self.run_expand('不會用到', source='很短的原稿。' * 10)
        self.assertEqual(call.call_count, 0)
        self.row['text'] = '季線賣點：' + '跌破季線之後反彈到季線是賣點不是買點，' * 6
        self.signals = {'market': [self.row]}
        call = self.run_expand('不會用到')
        self.assertEqual(call.call_count, 0)

    def test_only_once_per_day(self):
        self.run_expand('季線賣點：太短。')
        call = self.run_expand('季線賣點：太短。')
        self.assertEqual(call.call_count, 0)

    def test_wired_into_article_minimums(self):
        src = (ROOT / 'pipeline' / 'pipeline.py').read_text(encoding='utf-8')
        body = src[src.index('def ensure_article_minimums'):src.index('def _parse_review_json')]
        self.assertGreaterEqual(body.count('expand_short_lessons(signals, transcript, date_str)'), 2)


class Q4_HeldRowFallback(unittest.TestCase):

    def run_quarantine(self, open_position, results):
        row = {'name': '台積電', 'code': '2330', 'note': '台積電設備股概念受關注且具備前三季EPS 66塊。'}
        signals = {'holdings': [row], '_verdicts': {'2330': {'open': open_position}}}
        with mock.patch.object(p, 'quality_overview', side_effect=[(None, list(r), []) for r in results]), \
             contextlib.redirect_stdout(io.StringIO()):
            p.quarantine_public_rows(signals, FILLER_A)
        return signals

    def test_held_on_record_keeps_row_with_fixed_sentence(self):
        signals = self.run_quarantine(True, [['來源主體尚未核實'], []])
        self.assertEqual(len(signals['holdings']), 1)
        self.assertEqual(signals['holdings'][0]['note'], '台積電為紀錄上仍持有的會員持股，今天有點名本股，部位不變。')
        self.assertFalse(signals.get('_publication_quarantine'))

    def test_not_on_record_still_quarantined(self):
        signals = self.run_quarantine(False, [['來源主體尚未核實']])
        self.assertEqual(signals['holdings'], [])
        self.assertEqual(len(signals['_publication_quarantine']), 1)

    def test_fallback_failing_still_quarantined(self):
        signals = self.run_quarantine(True, [['名稱對不到代號'], ['名稱對不到代號']])
        self.assertEqual(signals['holdings'], [])
        self.assertEqual(len(signals['_publication_quarantine']), 1)

    def test_watch_rows_unchanged(self):
        row = {'name': '台積電', 'code': '2330', 'reason': '借來的說明。'}
        signals = {'watch_watch': [row], '_verdicts': {'2330': {'open': True}}}
        with mock.patch.object(p, 'quality_overview', return_value=(None, ['來源主體尚未核實'], [])), \
             contextlib.redirect_stdout(io.StringIO()):
            p.quarantine_public_rows(signals, FILLER_A)
        self.assertEqual(signals['watch_watch'], [])


class Q8_WeeklyNoteCheckedMark(unittest.TestCase):

    def test_checked_mark_passes(self):
        sys.path.insert(0, str(ROOT / 'scripts' / 'weekly_review'))
        sys.path.insert(0, str(ROOT / 'scripts' / 'daily_review'))
        import week
        items = [{'category': 'holdings', 'name': '宜鼎', 'note': '我有宜鼎。'}]
        base = {'差異類型': '個股說明疑點', '處理': '已修正'}
        self.assertEqual(week.judge(dict(base, 修正後='改寫：點名持有'), items)[0], '需人工')
        self.assertEqual(week.judge(dict(base, 修正後='【已核原稿】改寫：點名持有'), items)[0], '通過')
        self.assertEqual(week.judge(dict(base, 處理='週檢討確認已正確'), items)[0], '通過')


if __name__ == '__main__':
    unittest.main()
