"""2026/12/11 週檢討（週五正式排程）：一條通用規則——兩字股名的身分語境補上「我也有X」「買跌的X」與公司並列名單。

成因：tuning.md 第 1 節「名稱身分」與「門檻過嚴」交界；最早分歧在分類裁決之後的身分核對
（apply_verdicts「身分未確認，不改列公開」、drop_ordinary_word_rows「缺少可辨的股名語境，不據此開持股」）。
問卷已判出公開分類，兩字名稱卻因原句沒有「我有／買／叫做」緊貼在前而被當成可能的一般詞，留在不公開：
- 12/07「我也有祥碩啊。我有亞德客啊。我有宜鼎啊。」祥碩（紀錄上 15 天內有持股列）被擋，同句的宜鼎、亞德客照常列。
- 12/07「所以今天反而是你要去賣中華電信、台灣大、遠傳，因為這三檔叫做避險股」遠傳被擋，台灣大照常列。
- 12/09「你們要買去買跌的宜鼎。」「我昨天講台積電，台達電，宜鼎。」宜鼎（紀錄上未出場）被擋。
- 12/10「跌的台積電，跌的台達電，跌的宜鼎。」宜鼎再被擋。
依據：裁示紀錄 11/24「紀錄上持有被點名＝會員持股」、12/09「並列股名共用一個裁決」與 12/04 華城（審核不要過嚴）。
只確認身分；分類仍由問卷與既有門檻決定，不寫股名特例、不動票數門檻。

反例：「台積電、世界先進」的「世界」、「台積電，大量出貨」的「大量」、引導字不同的並列（「跌的台積電，買的大量」）、
前一項不是公司（「我們去走走，華城」）、還有 12/09 已有的「全世界」「去華城那邊走走」。
"""
import contextlib
import io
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

CODES = {'5269': '祥碩', '1590': '亞德客-KY', '5289': '宜鼎', '2412': '中華電', '3045': '台灣大', '4904': '遠傳',
         '2330': '台積電', '2308': '台達電', '5347': '世界先進', '3167': '大量', '1519': '華城', '2303': '聯電'}

# 本週原句（原稿逐字，去掉空白）
ASMEDIA_1207 = '啊，因為我手中不是每股票。對不對？我也有祥碩啊。我有亞德客啊。我有宜鼎啊。我幹嘛一直買啊？'
FAR_EAST_1207 = '所以今天反而是你要去賣中華電信、台灣大、遠傳，因為這三檔叫做避險股。避險股今天大漲，不是代表這個行情'
INNODISK_1209 = '我說你們要買去買跌的台積電。你們要買去買昨天跌的台達電。你們要買去買跌的宜鼎。有沒有？'
INNODISK_1209_LIST = '那很多會員聽到我昨天講台積電，台達電，宜鼎。啊，我昨天又講什麼什麼'
INNODISK_1210 = '我就說你們就去買跌的，跌的台積電，跌的台達電，跌的 宜鼎。有沒有？我有沒有這麼講？'


def weak(name, code, text):
    with mock.patch.object(p, '_CODE_MAP', CODES):
        p._DIRECTORY_NAME_CACHE.clear()
        return p._weak_name_explicitly_stock(name, code, FILLER_A + text + FILLER_B)


class A_OwnershipAndBuyLeadIn(unittest.TestCase):
    """「我也有／我還有／你們有X」「買跌的X」：持有與買進的對象就是股票。"""

    def test_wo_ye_you_asmedia(self):
        self.assertTrue(weak('祥碩', '5269', ASMEDIA_1207))

    def test_mai_die_de_innodisk(self):
        self.assertTrue(weak('宜鼎', '5289', INNODISK_1209))

    def test_ordinary_word_after_you_still_blocked(self):
        # 「我也有大量出貨」的大量是一般詞：_ORDINARY_AFTER 先排除，不因前面的「我也有」成立
        self.assertFalse(weak('大量', '3167', '這一波我也有大量出貨的經驗，大家參考。'))

    def test_without_lead_in_still_blocked(self):
        self.assertFalse(weak('祥碩', '5269', '這一個邏輯很祥碩，大家參考。'))


class B_ParallelCompanyList(unittest.TestCase):
    """前一項是已核實公司提及、同一個引導字的並列名單成員，身分由名單決定。"""

    def test_far_eastone_after_taiwan_mobile(self):
        self.assertTrue(weak('遠傳', '4904', FAR_EAST_1207))

    def test_innodisk_comma_list(self):
        self.assertTrue(weak('宜鼎', '5289', INNODISK_1209_LIST))

    def test_innodisk_same_lead_in(self):
        self.assertTrue(weak('宜鼎', '5289', INNODISK_1210))

    def test_name_inside_longer_name_not_member(self):
        # 「世界先進」的「世界」後面接「先進」，不是名單的一項
        self.assertFalse(weak('世界', '5347', '我看的是台積電、世界先進的變化很快，對不對。'))

    def test_ordinary_word_after_company_not_member(self):
        self.assertFalse(weak('大量', '3167', '你看台積電，大量出貨的時候要小心。'))

    def test_lead_in_must_match(self):
        self.assertFalse(weak('華城', '1519', '跌的台積電，去的華城，很好玩。'))

    def test_previous_item_must_be_company(self):
        self.assertFalse(weak('華城', '1519', '我們去走走，華城，天氣很好。'))

    def test_parallel_helper_direct(self):
        flat = p.re.sub(r'\s', '', FAR_EAST_1207)
        i = flat.index('遠傳')
        with mock.patch.object(p, '_CODE_MAP', CODES):
            p._DIRECTORY_NAME_CACHE.clear()
            spans = p._company_mention_spans('遠傳', '4904', flat)
            self.assertTrue(p._parallel_company_list_member(flat, i, i + 2, spans))
            j = flat.index('避險股')
            self.assertFalse(p._parallel_company_list_member(flat, j, j + 2, spans))


class C_PreviousRulingsUnchanged(unittest.TestCase):
    """12/09 已有的正反例照舊。"""

    def test_world_ordinary(self):
        self.assertFalse(weak('世界', '5347', '全世界是不是都在等利率？這個才是重點。'))

    def test_huacheng_place(self):
        self.assertFalse(weak('華城', '1519', '我們去華城那邊走走，天氣很好。'))


if __name__ == '__main__':
    unittest.main()
