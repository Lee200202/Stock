"""2026/12/18 週檢討（週五正式排程）：一條通用規則——①③重點寫入前把價位的中文數字換成阿拉伯數字。

成因：tuning.md 第 1 節沒有完全對應的一類，最接近「流程順序」：個股說明在寫入前有 public_number_digits
換數字寫法，①盤勢與③教學重點卻刻意不換（當時理由是網站從稽核分頁重組、怕信和網站寫法不同），
所以模型把原稿的「3718」寫成「三七一八元」時沒有任何一步接住。最早分歧在撰稿（①③）之後、寫入稽核之前。
依據：裁示紀錄 11/24「公開說明的價位一律寫阿拉伯數字」「個股說明與①③…價位寫阿拉伯數字」；
管理者 12/14 交辦「主流程①③寫入前套 digits_for_reading 的價位換寫…補逐字唸法（三七一八）」。

案例（12/14 ③教學重點，每日複核明確錯誤）：「一百塊」「九十八塊」「三七一八元」「三六六○元」，
原稿是「平均成本，」「3718。」「這一天低點是 3660。」。

改法：
1. chapter_number_digits：①③（signals['market'] / ['lessons'] 的 text）在存「逐字稿判讀稽核」之前換一次，
   網站（從稽核重組）與信（同一份 signals 組文章）寫法相同；public_number_digits 仍不動①③（既有測試）。
2. digits_for_reading 補逐字唸法：一到九開頭、3～6 個連續國字數字（含〇、○、零），後面接元／塊／點／張
   或有價位語境才換。
3. 回測發現既有換寫把「週五千元以上」（週五＋千元以上）換成「週5000元」：週、周、禮拜、星期後面的國字不換。

反例：「七八元」（兩個字，七到八元）、「一兩百元」、「二〇二六年」、「第一二三點」、「做了三十年」、
「週五千元以上」、「禮拜三千張」，以及個股說明欄位不由 chapter_number_digits 處理。
"""
import contextlib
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

FILL_BEFORE = '今天盤面量能偏低，大家先把情緒放下來。'
FILL_AFTER = '這個觀念大家回去自己再想一想。'


class SpelledDigits(unittest.TestCase):
    def test_12_14_lesson_prices(self):
        # 12/14 ③第 2、3 點的寫法（逐字唸法與位數唸法混用），前後加無關句
        text = (FILL_BEFORE + '護盤基金最近20個交易日買進聯發科6000多張，平均成本三七一八元，'
                '單日買100億那天低點三六六○元，股價從一百塊跌到九十八塊也不要慌。' + FILL_AFTER)
        out = p.digits_for_reading(text)
        self.assertIn('平均成本3718元', out)
        self.assertIn('低點3660元', out)
        self.assertIn('從100塊跌到98塊', out)
        self.assertEqual(p.cn_number_leftovers(out), [])
        self.assertTrue(out.startswith(FILL_BEFORE) and out.endswith(FILL_AFTER))

    def test_price_context_without_unit(self):
        self.assertEqual(p.digits_for_reading('成本三七一八'), '成本3718')
        self.assertEqual(p.digits_for_reading('三六六○以下就是買點'), '3660以下就是買點')
        self.assertEqual(p.digits_for_reading('指數來到二三八○○點'), '指數來到23800點')
        self.assertEqual(p.digits_for_reading('一一〇點'), '110點')

    def test_not_exact_or_not_price(self):
        for text in ('七八元', '一兩百元', '二〇二六年', '第一二三點', '做了三十年', '五四三二一',
                     '一二三四五六七八', '三四千張'):
            self.assertEqual(p.digits_for_reading(text), text, text)

    def test_weekday_is_not_quantity(self):
        # 11/23 ③實際句子：「週五千元以上的股票有22檔跌停」是週五＋千元以上
        self.assertEqual(p.digits_for_reading('週五千元以上的股票有22檔跌停'), '週五千元以上的股票有22檔跌停')
        self.assertEqual(p.digits_for_reading('禮拜三千張'), '禮拜三千張')
        self.assertEqual(p.digits_for_reading('星期二三百點'), '星期二三百點')
        # 星期以外照常換
        self.assertEqual(p.digits_for_reading('五千元以上'), '5000元以上')
        self.assertEqual(p.digits_for_reading('漲三倍'), '漲3倍')


class ChapterDigits(unittest.TestCase):
    def test_market_and_lessons_converted_notes_untouched(self):
        signals = {
            'market': [
                {'kind': 'view', 'text': FILL_BEFORE + '平均成本三七一八元、低點三六六○元。', '_evidence_verified': True},
                {'kind': 'level', 'text': '大盤從一百塊的高價股開始殺，量能八千三百九十二億。', '_evidence_verified': True},
                {'kind': 'flow', 'text': '電子跌完換金融，金融跌完換塑化。'},
            ],
            'lessons': [{'text': '跌到九十八塊不要賣'}],
            'holdings': [{'name': '台積電', 'note': '一百元以下'}],
            'watch_avoid': [{'name': '環球晶', 'reason': '二百元太貴'}],
        }
        with contextlib.redirect_stdout(io.StringIO()):
            p.chapter_number_digits(signals)
        self.assertEqual(signals['market'][0]['text'], FILL_BEFORE + '平均成本3718元、低點3660元。')
        self.assertEqual(signals['market'][1]['text'], '大盤從100塊的高價股開始殺，量能8392億。')
        self.assertEqual(signals['market'][2]['text'], '電子跌完換金融，金融跌完換塑化。')
        self.assertTrue(signals['market'][0]['_evidence_verified'])
        self.assertEqual(signals['lessons'][0]['text'], '跌到98塊不要賣')
        # 個股說明仍由 public_number_digits 負責，這裡不碰
        self.assertEqual(signals['holdings'][0]['note'], '一百元以下')
        self.assertEqual(signals['watch_avoid'][0]['reason'], '二百元太貴')

    def test_article_uses_converted_text(self):
        signals = {'market': [{'kind': 'view', 'text': '平均成本三七一八元', '_evidence_verified': True}]}
        with contextlib.redirect_stdout(io.StringIO()):
            p.chapter_number_digits(signals)
            article = p.canonical_article(signals, '2026/12/14')
        self.assertIn('平均成本3718元', article)
        self.assertNotIn('三七一八', article)

    def test_empty_and_odd_rows(self):
        signals = {'market': [None, 'x', {'text': ''}, {'text': None}]}
        with contextlib.redirect_stdout(io.StringIO()):
            p.chapter_number_digits(signals)
        self.assertEqual(signals['market'][2]['text'], '')

    def test_called_before_evidence_audit_in_main_flow(self):
        src = (ROOT / 'pipeline' / 'pipeline.py').read_text(encoding='utf-8')
        at = src.index('signals = chapter_number_digits(signals)')
        nxt = src.index("save_evidence_audit(ss, video['id'], date_str, TX['audit'], signals)", at)
        self.assertLess(nxt - at, 200)
        self.assertLess(at, src.index('signals = public_number_digits(signals)\n    article = build_article('))


if __name__ == '__main__':
    result = unittest.main(exit=False, verbosity=1).result
    if not result.wasSuccessful():
        sys.exit(1)
    print('2026/12/18 週檢討：①③價位寫阿拉伯數字、逐字唸法換寫、星期幾不當數量通過')
