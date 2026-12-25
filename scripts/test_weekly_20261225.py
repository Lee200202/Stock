"""2026/12/25 週檢討：族群結論的成員，講者明說是該族群時也要列（裁示 12/11 Q1 乙的第二種情況）。

12/11 Q1 乙：族群「不要碰／不能買」的結論只傳給和結論同一段、或講者明說是該族群成員的名單。
原本 group_conclusion_member 只認頓號／逗號相連的公司名單，本週兩天四檔漏收（12/21 禾伸堂、12/24 南電、景碩；
12/21 南電、環球晶句中沒說族群，仍不列，列為待管理者題）。新增 group_member_stated：
甲、點名本股後緊接回指「這是不是我跟你們講的舊五大族群？」；
乙、本股那一句自己帶出族群名稱，而這個名稱就在以「族群」收尾的結論後面那串族群名單裡。
兩種都仍要：本股名字前後 350 字內有族群層級禁令、本股那一句沒有買進或看漲說法。
原句取自 12/21、12/24 原稿；反例取自 12/11 測試既有的「五大族群不要碰。華新科今天跌停。」與 12/24 會員來訊名單。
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

FILLER_A = '今天天氣不錯，大家早安。我們先看一下大盤，今天量縮。'
FILLER_B = '好，我們等一下再講下一段，先休息一下，喝口水。'
CODES = {'2327': '國巨', '2492': '華新科', '6488': '環球晶', '8046': '南電', '3189': '景碩', '3026': '禾伸堂',
         '2330': '台積電', '2308': '台達電', '8358': '金居', '2368': '金像電', '2340': '台亞'}

# 12/21 原稿（禾伸堂：句中帶出「被動元件」，就在「不要買的幾個族群」後面的名單裡）
PASSIVE_1221 = ('再來，我現在問你們一件事情，你們有沒有覺得張震過去告訴你們不要買的幾個族群，被動元件啦，矽晶圓啦，銅箔基板啦，有沒有？'
                '我有沒有講這幾個？你有沒有發現他們這一波就算漲，漲好慢。來，給你看今天大漲，南電有漲跟沒漲一樣。'
                '你有沒有注意？你有沒有注意？來，今天大漲，禾伸堂還在跌，被動元件。你有沒有注意？今天大漲，怎麼環球晶鑰匙不活的？')
# 12/24 原稿（南電、景碩：點名後緊接「這是不是我跟你們講的舊五大族群？」，同段「五大族群不能碰」）
ETF_1224 = ('來，再給你們看。00403A，過去愛國劇愛得要死，現在完蛋了，在出國劇。他在出輕景碩，0張，0張，你有沒有看到？'
            '來，00991A，在出南電，在出南電。來，這是不是我跟你們講的舊五大族群？舊的五大族群，那舊的五大族群他們每一個都在出，'
            '因為沒有人在管績效了，好，我再給你看一下，還有更多嘞。他在出什麼？他在出新星，他在出新星，所以投資朋友你，'
            '你有沒有注意到，張正為什麼勾扎勾扎就跟你講五大族群不能碰？對不對？')
# 12/24 會員來訊（族群結論與名單同一句、名單夾兩個聽錯名字）：不由新規則接手
MEMBER_1224 = ('之前我好羨慕我朋友他們有買國巨、緊鎖、星星、台亞、金居、金像電，偏偏張總你說，五大族群不能買，所以我們都沒買，'
               '當時好羨慕哦，現在他們死得亂七八糟。')


def flat_hit(name, text):
    flat = p.re.sub(r'\s', '', FILLER_A + text + FILLER_B)
    i = flat.index(name)
    return p.group_member_stated(flat, i, i + len(name))


class GroupMemberStated(unittest.TestCase):

    def test_recall_sentence_after_member(self):
        for name in ('南電', '景碩'):
            with self.subTest(name=name):
                self.assertIn('這是不是我跟你們講的舊五大族群', flat_hit(name, ETF_1224))

    def test_group_name_in_member_sentence(self):
        self.assertIn('被動元件', flat_hit('禾伸堂', PASSIVE_1221))

    def test_member_without_group_word_not_stated(self):
        # 12/21 南電、環球晶句中沒說族群，也沒有回指句：不由程式補（待管理者）
        for name in ('南電', '環球晶'):
            with self.subTest(name=name):
                self.assertEqual(flat_hit(name, PASSIVE_1221), '')

    def test_single_mention_after_ban_not_stated(self):
        self.assertEqual(flat_hit('華新科', '五大族群不要碰。華新科今天跌停。'), '')

    def test_recall_without_group_ban_not_stated(self):
        text = '來，在出南電，在出南電。這是不是我跟你們講的舊五大族群？他們每一個都在出。'
        self.assertEqual(flat_hit('南電', text), '')

    def test_buy_sentence_not_stated(self):
        text = ('五大族群不要碰。台達電可以買，會上去。這是不是我跟你們講的新五大族群？')
        self.assertEqual(flat_hit('台達電', text), '')

    def test_recall_too_far_not_stated(self):
        text = ('五大族群不能碰。在出南電。你有沒有看到？大盤今天量縮。我們等一下再看。'
                '這是不是我跟你們講的舊五大族群？')
        self.assertEqual(flat_hit('南電', text), '')

    def test_same_sentence_list_left_to_list_rule(self):
        for name in ('國巨', '金居', '金像電', '台亞'):
            with self.subTest(name=name):
                self.assertEqual(flat_hit(name, MEMBER_1224), '')

    def test_group_word_list_needs_two_items(self):
        text = '張震過去告訴你們不要買的族群，被動元件，你有沒有發現。禾伸堂還在跌，被動元件。'
        self.assertEqual(flat_hit('禾伸堂', text), '')

    def test_wired_into_group_conclusion_member(self):
        with mock.patch.object(p, '_CODE_MAP', CODES):
            p._DIRECTORY_NAME_CACHE.clear()
            got = p.group_conclusion_member(['南電'], '8046', FILLER_A + ETF_1224 + FILLER_B)
            self.assertIn('講者明說是該族群成員', got)
            got = p.group_conclusion_member(['禾伸堂'], '3026', FILLER_A + PASSIVE_1221 + FILLER_B)
            self.assertIn('被動元件', got)
            self.assertEqual(p.group_conclusion_member(['環球晶'], '6488', FILLER_A + PASSIVE_1221 + FILLER_B), '')
            p._DIRECTORY_NAME_CACHE.clear()


if __name__ == '__main__':
    unittest.main()
