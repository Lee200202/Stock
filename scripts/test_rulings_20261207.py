"""2026/12/07 管理者（雲端工作階段）：拿線圖示範頭肩底的台達電 2308 漏列，南電是對照組。

成因：tuning.md 第 12 節「沒有候選」。原稿「我用哪一隻股票？我用2308，好。我用這一支股票來跟你們講。」
只念一次代號、沒念股名；名稱盤點只認「股票／代號／這一支」緊貼在代號前面（12/04 週檢討），
「哪一隻股票？我用」沒有收，整檔沒有進問卷。畫面辨識那一段也沒讀到這張圖。
- 判斷（管理者確認）：「這個是不是一個頭肩底？…所以你在等它下來，這邊買，沒錯」是對本股的條件式進場看法，
  不是只示範方法（12/01：有本股自己的看法或指示就列個股），列觀望注意；
  對照組南電「它沒有頭肩底的樣子…所以這一種股票不要亂接」是本股的禁止指示，列觀望不碰（網站已列）。
- 修法：一、名稱盤點多收兩種念法（自問「哪一隻股票？」後念出代號；「我用」代號後兩句內又說「這一支股票」），
  只產生候選，身分與分類仍交問卷；二、問卷與擷取的依據題寫明「示範形態時說了本股該怎麼做＝speaker_judgment」；
  三、「不要亂接」算本股當下指令，v47「只示範不列」不吃掉它。裁決版號 v50。

同義示範說法（追查）：「拿／用／以／舉 XXXX 來看／來講／為例／當例子」也收；網站公開原稿 44 個交易日（10/01–12/07）新增 0 檔。
反例：價位與金額（「我用2000塊買」「用2280買的」「我用3615，一定破」）、只說「我用2280」而後面沒有「這一支股票」都不算。
近 25 個交易日（11/02–12/04）保存原稿新舊盤點結果相同（本機唯讀比對，2026/12/07）。
"""
import contextlib
import io
import os
import re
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

# 12/07 原稿原句（原稿 sha256 2a19d7a6…）
DELTA_1207 = ('那講到0050就讓我想到， 一件事情。這個就是我教你們的 頭肩底， 跟雙底的差別。'
              '一定要注意哦，來，我現在給你們看這個，來，看一下哦。我用 我用哪一隻股票？我用2308，好。'
              '我用這一支股票來跟你們講。因為說真的，有太多股票，我都記在腦金裡面，好。'
              '這個是不是一個頭肩底？對不對？所以你在等它下來，這邊買，沒錯。')
NANDIAN_1207 = ('這個有頭肩底嗎？沒有。所以南電， 所以這一種股票， 有可能會變這樣子。注意， 注意，它前面沒有大量。'
                '它的大量是跌破的喔，大量是在這邊喔。所以它沒有頭肩底的樣子。只能說它有可能會跌下來， 再這樣子啊。'
                '所以這一種股票不要亂接。')


def flat(text):
    return re.sub(r'\s', '', text)


def answer(raw, **fields):
    a = dict(about_itself=True, independent_analysis=False, content_role='independent_analysis',
             buy_today=False, sell_today=False, holding_now=False, past_trade=False,
             entry_for_new='none', now='none', tone='neutral', holder_advice='none', selection_intent='neutral',
             quotes={'stance': [raw], 'analysis': []})
    a.update(fields)
    return a


def klass(name, raw, **fields):
    return p.verdict_class(answer(raw, **fields), p._ev_norm(raw), [name])[0]


class A_BareCodeAskedOrUsed(unittest.TestCase):
    """名稱盤點：「哪一隻股票？我用2308」「我用2330，這一支股票」念一次也收。"""

    def test_delta_1207_is_candidate(self):
        self.assertIn('2308', p._bare_code_mentions(flat(FILLER_A + DELTA_1207 + FILLER_B)))

    def test_use_followed_by_this_stock(self):
        self.assertIn('2330', p._bare_code_mentions(flat(FILLER_A + '我們拿2330，這一支股票很好看。' + FILLER_B)))

    def test_prices_are_not(self):
        for text, code in (('我用2000塊買。', '2000'), ('你用哪一支股票？用2280買的。', '2280'),
                           ('我用2280，對不對？', '2280'), ('我用3615，一定破。', '3615'),
                           ('哪一支股票？1820、2025都買過。', '1820')):
            self.assertNotIn(code, p._bare_code_mentions(flat(FILLER_A + text + FILLER_B)), text)

    def test_example_frame_synonyms(self):
        """同義的示範說法（2026/12/07 追查）：拿／用／以／舉 代號 來看／來講／為例／當例子，念一次也收。"""
        for text in ('我們拿1234來看，這個是不是頭肩底？', '以1234為例，它前面沒有大量。',
                     '舉1234當例子，你看它的季線。', '我用1234這一支股票來講。', '我們就用1234來示範一下。'):
            self.assertIn('1234', p._bare_code_mentions(flat(FILLER_A + text + FILLER_B)), text)

    def test_example_frame_prices_are_not(self):
        for text, code in (('以2000點為例，你賺多少？', '2000'), ('拿1000張來看，成本多少？', '1000'),
                           ('用1500塊來算。', '1500'), ('拿1500來算，賺一成。', '1500'),
                           ('來到1234來看看有沒有站上。', '1234'), ('它在1234為例外。', '1234')):
            self.assertNotIn(code, p._bare_code_mentions(flat(FILLER_A + text + FILLER_B)), text)

    def test_1204_rules_unchanged(self):
        self.assertIn('1815', p._bare_code_mentions(flat(FILLER_A + '來，昨天最紅的股票，1815。昨天很強對不對？' + FILLER_B)))
        self.assertNotIn('2280', p._bare_code_mentions(flat(FILLER_A + '最後最高買點叫做2280，對不對？' + FILLER_B)))

    def test_inventory_lists_delta(self):
        segments = {'S0001': {'text': FILLER_A}, 'S0002': {'text': DELTA_1207}, 'S0003': {'text': FILLER_B}}
        with mock.patch.object(p, '_CODE_MAP', {'2308': '台達電', '2330': '台積電'}), \
                mock.patch.dict(p._INVENTORY_CACHE, {'key': None, 'names': {}, 'segments': {}}):
            found = {i['code']: i for i in p.source_inventory(segments)}
        self.assertIn('2308', found)
        self.assertEqual(found['2308']['refs'], ['S0002'])


class B_PatternDemoWithInstruction(unittest.TestCase):
    """示範形態時說了本股該怎麼做：等它下來這邊買＝觀望注意；不要亂接＝觀望不碰。只示範仍不列。"""

    def test_prompts_carry_the_rule_without_stock_names(self):
        for text in (p.ADJUDICATE_SYSTEM, p.EXTRACT_SYSTEM):
            at = text.index('示範形態（頭肩底、雙底、缺口）時')
            clause = text[at:text.index('2026/12/07 管理者', at)]
            for name in ('台達電', '南電', '2308', '8046'):
                self.assertNotIn(name, clause)
        for name in ('台達電', '南電'):
            self.assertNotIn(name, p.ADJUDICATE_SYSTEM)          # 問卷提示詞界線不含股名（v43）

    def test_verdict_version_v50(self):
        m = re.match(r'v(\d+)-(\d{8})', p.VERDICT_VERSION)
        self.assertTrue(m and int(m.group(1)) >= 50 and m.group(2) >= '20261207', p.VERDICT_VERSION)

    def test_delta_wait_to_buy_is_watch(self):
        raw = '這個是不是一個頭肩底？對不對？所以你在等它下來，這邊買，沒錯。'
        self.assertEqual(klass('2308', raw, entry_for_new='wait_condition', now='conditional',
                               view_basis='speaker_judgment'), 'watch_watch')
        # 依據答成只示範，但進場欄照原句填了等條件：v47 不吃掉
        self.assertEqual(klass('2308', raw, entry_for_new='wait_condition', now='conditional',
                               view_basis='example_only'), 'watch_watch')

    def test_nandian_dont_catch_survives_example_only(self):
        raw = '所以它沒有頭肩底的樣子。所以這一種股票不要亂接。'
        self.assertEqual(klass('南電', raw, entry_for_new='prohibit', now='prohibit', tone='bearish',
                               view_basis='example_only'), 'watch_avoid')

    def test_pure_demo_still_not_listed(self):
        raw = '那這一根 K 線最大量，這個以上一堆的人買， 這一根 K 線融資 斷頭。'
        self.assertEqual(klass('華新科', raw, entry_for_new='prohibit', now='prohibit', tone='bearish',
                               view_basis='example_only'), p.VERDICT_NEUTRAL_CLASS)


if __name__ == '__main__':
    unittest.main()
