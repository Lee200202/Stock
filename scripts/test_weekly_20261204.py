"""2026/12/04 週檢討（週五正式排程）：一條通用規則——原稿只念代號、沒念股名的股票要成為送裁決的候選。

成因：tuning.md 第 12 節「沒有候選」（名稱盤點沒有送到），最早分歧在擷取前的名稱盤點。
- 12/02「來，昨天最紅的股票，1815。」（富喬）只念一次代號；盤點原本要念滿三次才收，整檔沒有進問卷，
  接著的「你今天去買這一種彈到季線的股票」是本股今天不該買的判斷（每日複核判觀望不碰）。
- 12/04「好，5289 現在在跌張震的股票嘛，對不對？…會不會上來？會啊」（宜鼎，紀錄上未出場）：代號在句首當主詞，
  前面只有語助詞，原本只認「叫做／代號／這一支」引出的念法，紀錄上部位的補候選沒有啟動。
- 依據：tuning.md 第 2 節（念出代號時保留身分待辨候選，不直接補交易）、裁示紀錄 11/24（紀錄上持有被點名＝會員持股）、
  12/01（拿線圖講的股票，原稿有本股看法或指示就列個股）。只產生候選，分類與身分仍交問卷，不寫股名特例、不動門檻。

反例：價位與金額（「最高買點叫做2280」「2280以下隨便你們買」「1,820、2,025、2135，2330」）、一串數字、
後面接低點缺口（「5289，一定破」）都不算。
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

# 本週原句（每日複核差異明細與原稿）
FUQIAO_1202 = '你只要記得這個，來，我再用這個邏輯給你看。來，昨天最紅的股票，1815。昨天很強對不對？'
INNODISK_1204 = ('好，啊來，那看一下 8299 是不是已經到季線了，所以你來看他到季線有沒有整理四天的。你有沒有看到？'
                 '好，5289 現在在跌張震的股票嘛，對不對？張震跟你分析股票絕對不會只想漲的啦，啊，張震的股票嘛，'
                 '啊，會不會上來？會啊，季線地加，它只是在走這個模式而已啊。')

# 反例：保留日與本週原稿裡的價位念法
PRICE_1201 = ('包括上個禮拜五，我說你真的不知道要買什麼，就買台積電2280，張震是不是從1,820、2,025、2,135，'
              '最後最高買點叫做2280，對不對？好，2280，來，我們來看台積電現在幾塊錢。')
PRICE_LIST = '我買的價位是2135，2330，最後才到2280以下。'


def flat(text):
    return p.re.sub(r'\s', '', text)


class A_BareCodeOnce(unittest.TestCase):
    """名稱盤點：「股票／代號／這一支」引出、後面緊接句讀的代號，念一次也算。"""

    def test_fuqiao_single_mention_is_candidate(self):
        self.assertIn('1815', p._bare_code_mentions(flat(FILLER_A + FUQIAO_1202 + FILLER_B)))

    def test_price_after_jiaozuo_is_not(self):
        # 只念一次的「叫做2280」是價位：「叫做／就是」不在念一次就收的引出詞裡（念滿三次的舊規則不在本條範圍）
        got = p._bare_code_mentions(flat(FILLER_A + '最後最高買點叫做2280，對不對？' + FILLER_B))
        self.assertNotIn('2280', got)
        got = p._bare_code_mentions(flat(FILLER_A + '這一支就是2135。' + FILLER_B))
        self.assertNotIn('2135', got)

    def test_stock_intro_followed_by_price_unit_is_not(self):
        got = p._bare_code_mentions(flat(FILLER_A + '這支股票，2000塊就可以買了。' + FILLER_B))
        self.assertNotIn('2000', got)

    def test_stock_intro_followed_by_number_list_is_not(self):
        got = p._bare_code_mentions(flat(FILLER_A + '這一支股票，1820、2025都買過。' + FILLER_B))
        self.assertNotIn('1820', got)

    def test_three_mentions_rule_unchanged(self):
        text = FILLER_A + '4526再抱嗎？這隻股票是什麼？4526。我說4526可以抱。' + FILLER_B
        self.assertIn('4526', p._bare_code_mentions(flat(text)))

    def test_inventory_lists_code_only_stock(self):
        segments = {'S0001': {'text': FILLER_A}, 'S0002': {'text': FUQIAO_1202}, 'S0003': {'text': FILLER_B}}
        with mock.patch.object(p, '_CODE_MAP', {'1815': '富喬', '2330': '台積電'}), \
                mock.patch.dict(p._INVENTORY_CACHE, {'key': None, 'names': {}, 'segments': {}}):
            found = {i['code']: i for i in p.source_inventory(segments)}
        self.assertIn('1815', found)
        self.assertEqual(found['1815']['refs'], ['S0002'])


class B_OpenPositionClauseStart(unittest.TestCase):
    """紀錄上部位：代號在句首當主詞（前面只有句讀或語助詞），也算念出本股代號。"""

    def test_innodisk_clause_start(self):
        self.assertEqual(p.open_position_code_mention('5289', FILLER_A + INNODISK_1204 + FILLER_B), '5289')

    def test_existing_intro_still_works(self):
        self.assertEqual(p.open_position_code_mention('6719', FILLER_A + '我跟你講，這一支叫做6719，好好注意。' + FILLER_B), '6719')

    def test_price_list_is_not(self):
        self.assertEqual(p.open_position_code_mention('2330', FILLER_A + PRICE_LIST + FILLER_B), '')
        self.assertEqual(p.open_position_code_mention('2135', FILLER_A + PRICE_1201 + FILLER_B), '')

    def test_level_after_code_is_not(self):
        self.assertEqual(p.open_position_code_mention('5289', FILLER_A + '我說，5289，一定破。' + FILLER_B), '')
        self.assertEqual(p.open_position_code_mention('5289', FILLER_A + '好，5289是最低點。' + FILLER_B), '')

    def test_price_unit_after_code_is_not(self):
        self.assertEqual(p.open_position_code_mention('2280', FILLER_A + '好，2280以下隨便你們買。' + FILLER_B), '')

    def test_mid_sentence_number_is_not(self):
        self.assertEqual(p.open_position_code_mention('5289', FILLER_A + '它現在5289了嗎？' + FILLER_B), '')


if __name__ == '__main__':
    unittest.main()
