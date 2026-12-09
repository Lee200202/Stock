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

    def test_plain_mention_still_needs_context(self):
        self.assertFalse(p._weak_name_explicitly_stock('華城', '1519', '我們去華城那邊走走，天氣很好。'))


class PromptClauses(unittest.TestCase):
    def test_market_prompt_has_sector_rotation(self):
        self.assertIn('族群輪動也是盤勢', p.POLICY + getattr(p, 'EXTRACT_SYSTEM', ''))

    def test_extract_rule_one_line_direction_and_group_members(self):
        self.assertIn('七之一、一句帶過但有方向的本股判斷也要收', p.POLICY + getattr(p, 'EXTRACT_SYSTEM', ''))

    def test_questionnaire_rulings(self):
        self.assertIn('2026/12/09 管理者裁示（通用）', p.ADJUDICATE_SYSTEM)
        self.assertIn('只說法人或ETF在買賣這些成員、沒有下結論，仍是price_move_only', p.ADJUDICATE_SYSTEM)

    def test_prompt_rules_carry_no_stock_names(self):
        i = p.POLICY.find('七之一')
        clause = p.POLICY[i:p.POLICY.find('八之一', i)]
        for name in ('台塑', '台化', '光寶科', '大銀微', '台達電'):
            self.assertNotIn(name, clause)

    def test_verdict_version_bumped(self):
        self.assertTrue(p.VERDICT_VERSION.startswith('v51-'))


if __name__ == '__main__':
    unittest.main()
