"""2027/01/01 週檢討（週五正式排程，本週 2026/12/28–12/31）：兩條通用規則——代號與價位不互認。

成因（tuning.md 第 1 節）：最接近「一般詞撞名／名稱身分」的數字版——同一個四位數，流程把價位當成代號、
又把代號當成價位。依據：裁示紀錄 10/28、11/24「價位要是原稿講過的股價」；分類裁決基準現行決策順序第 1 條
「代號存在不等於名稱配對正確」；tuning.md 第 2 節「數字也可能是價位、年份或聽打錯字」。

規則一（名稱盤點，_bare_code_mentions）：緊接在「目標」後面、或後面緊接「（我的）（下一個）目標」的四位數是目標價，
不是代號。原本只排除「目標價」。
  正例：12/28「這一檔股票，下一個目標，1540。…下一個目標1540…1540，我的下一個目標。」（每日複核明確錯誤：
  流程列成 1540 喬福，全稿沒有喬福）。
  反例：只念代號三次的「這隻股票是什麼？4526」類、「目標股票是2330」（中間有其他字）、自問「哪一隻股票？我用2308」。

規則二（價位校對，normalize_price_fields → price_is_own_code）：觀望兩類與會員持股的價位欄數字就是本股代號，
而且原文每一次念到這個數字都緊貼本股名稱（代號＋股名或股名＋代號），改為「未說明」；買賣列是成交事實，不動。
  正例：12/31「5483中美晶是不是也綁在一起之後就上去了？」（價位欄填 5483）、「1590亞德客是不是綁在一起了？」（填 1590）。
  反例：同一個數字有一次不貼股名（「台積電來到2330」）、價位不是代號、買入列。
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

FILL_BEFORE = '今天盤面量能偏低，大家先把情緒放下來，不要一直看盤。'
FILL_AFTER = '這個觀念大家回去自己再想一想，下課前我再講一次。'


def flat(text):
    return p.re.sub(r'\s', '', text)


class TargetPriceIsNotCode(unittest.TestCase):
    def test_12_28_target_price_not_code(self):
        # 12/28 原句（前後加無關句）：三次都和「目標」相鄰
        text = flat(FILL_BEFORE + '你有沒有看到這邊？這一檔股票，下一個目標，1540。就是這一條線，我直接跟你講，'
                    '下一個目標1540，好。來，我直接寫給你看了。1540，我的下一個目標。啊這一個地方今天跌。' + FILL_AFTER)
        self.assertNotIn('1540', p._bare_code_mentions(text))

    def test_code_said_three_times_still_counts(self):
        # 反例：只念代號三次（2026/10/28 東台 4526 類），不受影響
        text = flat(FILL_BEFORE + '老師早，4526再抱嗎？這隻股票是什麼？4526。大家看一下4526。' + FILL_AFTER)
        self.assertIn('4526', p._bare_code_mentions(text))

    def test_target_with_other_words_between_not_excluded(self):
        # 反例：「目標股票是2330」中間有其他字，不套用；念三次照舊算代號
        text = flat(FILL_BEFORE + '我的目標股票是，2330。來看2330。2330，你看這邊。' + FILL_AFTER)
        self.assertIn('2330', p._bare_code_mentions(text))

    def test_asked_code_once_still_introduced(self):
        # 反例：12/07 管理者「我用哪一隻股票？我用2308，好。」照舊收
        text = flat(FILL_BEFORE + '我用哪一隻股票？我用2308，好。我用這一支股票來跟你們講。' + FILL_AFTER)
        self.assertIn('2308', p._bare_code_mentions(text))

    def test_target_price_after_only(self):
        # 「1540，我的下一個目標」單獨出現三次也不算代號
        text = flat(FILL_BEFORE + '1540，我的下一個目標。1540是我的目標。1540，下一個目標。' + FILL_AFTER)
        self.assertNotIn('1540', p._bare_code_mentions(text))


class PriceIsNotOwnCode(unittest.TestCase):
    def row(self, **kw):
        base = {'name': '中美晶', 'code': '5483', 'price': '5483', 'price_evidence': '',
                'evidence': [FILL_BEFORE + '6488環球晶已經上去嘛，綁在一起了，上去了。'
                             '5483中美晶是不是也綁在一起之後就上去了？' + FILL_AFTER],
                'reason': '中美晶也綁在一起之後就上去，整理完準備轉強、三線合一。'}
        base.update(kw)
        return base

    def test_12_31_zhongmeijing_code_in_price(self):
        row = self.row()
        self.assertTrue(p.price_is_own_code(row))
        sig = {'watch_watch': [row]}
        with contextlib.redirect_stdout(io.StringIO()):
            p.normalize_price_fields(sig)
        self.assertEqual(sig['watch_watch'][0]['price'], '未說明')

    def test_12_31_airtac_code_in_price_holdings(self):
        # 名稱被擷取成「亞德客是不」（12/31 實際寫法），正式名稱「亞德客-KY」念成「亞德客」
        row = {'name': '亞德客是不', 'code': '1590', 'price': '1590', 'price_evidence': '1590',
               'aliases': ['亞德客-KY'],
               'evidence': [FILL_BEFORE + '剛才跟你們講的， 5289宜鼎是不是也綁在一起了？1590亞德客是不是綁在一起了？' + FILL_AFTER],
               'note': '亞德客三線合一綁在一起。'}
        self.assertTrue(p.price_is_own_code(row))
        sig = {'holdings': [row]}
        with contextlib.redirect_stdout(io.StringIO()):
            p.normalize_price_fields(sig)
        self.assertEqual(sig['holdings'][0]['price'], '未說明')

    def test_number_also_said_as_price_kept(self):
        # 反例：同一個數字有一次不貼股名（「台積電來到2330」），可能真的是價位，不動
        row = {'name': '台積電', 'code': '2330', 'price': '2330', 'price_evidence': '台積電來到2330',
               'evidence': [FILL_BEFORE + '2330台積電，台積電來到2330，守住就沒事。' + FILL_AFTER]}
        self.assertFalse(p.price_is_own_code(row))

    def test_real_price_not_code(self):
        # 反例：價位不是代號
        row = self.row(price='150', price_evidence='150幾買進')
        self.assertFalse(p.price_is_own_code(row))

    def test_buy_row_price_untouched(self):
        # 反例：買賣列的價位是成交事實，規則二不動（display_price 照舊格式化）
        row = self.row()
        sig = {'buy': [row]}
        with contextlib.redirect_stdout(io.StringIO()):
            p.normalize_price_fields(sig)
        self.assertEqual(sig['buy'][0]['price'], '5483')

    def test_no_evidence_no_change(self):
        # 反例：證據裡一次都沒念到這個數字，沒有相鄰依據，不動
        row = self.row(evidence=[FILL_BEFORE + '中美晶是不是也綁在一起？' + FILL_AFTER], price_evidence='')
        self.assertFalse(p.price_is_own_code(row))


if __name__ == '__main__':
    unittest.main()
