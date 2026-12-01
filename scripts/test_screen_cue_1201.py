"""2026/12/01 管理者：畫面辨識要抓到「拿個股線圖講理論、沒唸股名」的時刻，第二次讀取改成前後 10 秒重讀，
並把每一列對回逐字稿。純函式測試，不連 Gemini、不連試算表。"""
import json
import os
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE), str(HERE / 'daily_review')]
os.environ.setdefault('GEMINI_API_KEY', 'offline')

import screen_contracts as s  # noqa: E402
from screen_refs import attach_transcript  # noqa: E402

CODES = {'8210': '勤誠', '8299': '群聯', '5289': '宜鼎', '2313': '華通', '2454': '聯發科'}


def obs(sec, code, name, kind='deictic', conf='清楚', scene='chart', match='same', said='它跌是從季線開始跌', heard='它'):
    raw = dict(time=s.hms(sec), said=said, heard=heard, screen_code=code, screen_name=name, confidence=conf,
               scene=scene, target_match=match, speech_kind=kind, note='K線圖左上角')
    got, _ = s.parse_report(json.dumps([raw], ensure_ascii=False), 0, 4000)
    return s.check_codes(got, CODES)[0]


class Prompt(unittest.TestCase):
    def test_teaching_kind_and_pattern(self):
        self.assertIn('teaching', s.KINDS)
        p = s.prompt(0, 900)
        self.assertIn('G. 拿畫面上某一檔個股的 K 線圖', p)
        self.assertIn('葛蘭碧', p)
        self.assertIn('teaching（', p)

    def test_theory_on_stock_chart_no_longer_excluded(self):
        self.assertNotIn('舉例的寓言或理論', s.EXCLUDE)
        self.assertNotIn('K 線、匯率、融資比、均線', s.EXCLUDE)
        self.assertIn('照 G 類列出', s.EXCLUDE)
        # 大盤、指數仍然排除
        self.assertIn('加權指數', s.EXCLUDE)

    def test_parse_keeps_teaching(self):
        it = obs(771, '8210', '勤誠', kind='teaching')
        self.assertEqual(it['speech_kind'], 'teaching')
        self.assertEqual(it['confidence'], '清楚')
        self.assertFalse(s.explicit(it))


class Windows(unittest.TestCase):
    def test_merge_nearby_and_skip_explicit(self):
        items = [obs(100, '8210', '勤誠', kind='teaching'), obs(112, '8210', '勤誠'),
                 obs(300, '8299', '群聯', kind='explicit', said='我要買群聯', heard='群聯'),
                 obs(500, '', '', conf='沒有顯示', scene='presenter', match='uncertain')]
        wins = s.cue_windows(items, pad=10)
        self.assertEqual(len(wins), 1)
        self.assertEqual(wins[0]['idx'], [0, 1])
        self.assertEqual((wins[0]['start'], wins[0]['end']), (90, 123))

    def test_span_cap_and_floor(self):
        items = [obs(5, '8210', '勤誠'), obs(40, '8210', '勤誠'), obs(80, '5289', '宜鼎')]
        wins = s.cue_windows(items, pad=10, max_span=60)
        self.assertEqual(wins[0]['start'], 0)
        self.assertTrue(all(w['end'] - w['start'] <= 60 for w in wins))
        self.assertEqual(sorted(i for w in wins for i in w['idx']), [0, 1, 2])

    def test_limit_keeps_teaching_and_deictic_first(self):
        items = [obs(100 * k, '8210', '勤誠', kind='other' if k % 2 else 'teaching') for k in range(1, 7)]
        wins = s.cue_windows(items, pad=10, limit=3)
        self.assertEqual(len(wins), 3)
        self.assertTrue(all(items[w['idx'][0]]['speech_kind'] == 'teaching' for w in wins))
        self.assertEqual([w['start'] for w in wins], sorted(w['start'] for w in wins))


class Merge(unittest.TestCase):
    def test_confirmed_stays_clear(self):
        first = [obs(771, '8210', '勤誠', kind='teaching')]
        wins = s.cue_windows(first)
        out = s.merge_cue(first, wins, [[obs(774, '8210', '勤誠', kind='teaching')]])
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0]['agreed'])
        self.assertEqual(out[0]['confidence'], '清楚')

    def test_other_stock_on_reread_downgrades(self):
        first = [obs(956, '8299', '群聯')]
        out = s.merge_cue(first, s.cue_windows(first), [[obs(958, '2313', '華通')]])
        a = [it for it in out if it['code'] == '8299'][0]
        self.assertEqual(a['confidence'], '模糊')
        self.assertIn('兩次讀到不同股', a['note'])

    def test_failed_reread_marks_note(self):
        first = [obs(1126, '5289', '宜鼎')]
        out = s.merge_cue(first, s.cue_windows(first), [None])
        self.assertEqual(out[0]['confidence'], '模糊')
        self.assertIn('前後 10 秒重讀失敗', out[0]['note'])

    def test_over_limit_marks_note(self):
        first = [obs(100, '8210', '勤誠'), obs(900, '5289', '宜鼎')]
        wins = s.cue_windows(first, limit=1)
        out = s.merge_cue(first, wins, [[obs(101, '8210', '勤誠')]])
        late = [it for it in out if it['code'] == '5289'][0]
        self.assertEqual(late['confidence'], '模糊')
        self.assertIn('超過重讀上限', late['note'])

    def test_agreed_pairs_are_not_reread(self):
        a = [obs(771, '8210', '勤誠', kind='teaching')]
        b = [obs(780, '8210', '勤誠', kind='teaching')]
        merged = s.consensus(a, b)
        self.assertTrue(merged[0]['agreed'])
        self.assertEqual(s.cue_windows(merged), [])

    def test_single_read_restored_then_confirmed(self):
        # 12/01：第二次整段讀取回空，第一次的清楚被降成模糊；重讀讀到同一檔就恢復清楚
        merged = s.consensus([obs(1126, '5289', '宜鼎')], [])
        self.assertEqual(merged[0]['confidence'], '模糊')
        wins = s.cue_windows(merged)
        self.assertEqual(len(wins), 1)
        out = s.merge_cue(merged, wins, [[obs(1128, '5289', '宜鼎')]])
        self.assertEqual(out[0]['confidence'], '清楚')
        self.assertTrue(out[0]['agreed'])
        self.assertNotIn('只有一次', out[0]['note'])

    def test_teaching_with_name_said_counts_as_explicit(self):
        it = obs(2212, '2454', '聯發科', kind='teaching', said='聯發科碰到季線了沒', heard='聯發科')
        self.assertTrue(s.explicit(it))
        self.assertFalse(s.needs_cue(it))

    def test_explicit_untouched(self):
        first = [obs(300, '8299', '群聯', kind='explicit', said='我要買群聯', heard='群聯')]
        out = s.merge_cue(first, s.cue_windows(first), [])
        self.assertTrue(out[0]['agreed'])
        self.assertTrue(s.explicit(out[0]))


RAW = ('各位全國投資朋友大家好，昨天漲了1,800點。37837這一個低點沒有跌破。'
       '葛蘭碧移動平均八大法則四個賣點，三個在季線，一個在季線上。'
       '很多會員都說張總，我有這一檔股票，今天來到季線，可不可以賣一次？'
       '今天一定所有人都在講這一支股票。哇，華通，你看，華通又漲停了。'
       '再季線以下你都不要理他，自然而然就會回到季線。')


class Align(unittest.TestCase):
    def test_finds_sentence(self):
        hit = s.align_transcript('三個賣點都在季線，一個在季線上', RAW)
        self.assertIsNotNone(hit)
        self.assertIn('季線上', hit['quote'])

    def test_unrelated_is_none(self):
        self.assertIsNone(s.align_transcript('黃金三千八百八', RAW))

    def test_time_window_limits_position(self):
        # 原話像開頭那句，但時間在影片尾段：限定位置後不能配到開頭
        hit = s.align_transcript('昨天漲了1800點', RAW, sec=3600, duration=3700)
        self.assertTrue(hit is None or hit['offset'] > len(RAW) * 0.5)

    def test_attach_rows(self):
        rows = [{'時間': '0:12:51', '講者原話': '我有這一檔股票，今天來到季線'},
                {'時間': '0:15:56', '講者原話': '一定所有人都在講這一支股票'}]
        out = attach_transcript(rows, RAW)
        self.assertIn('來到季線', out[0]['原稿對應'])
        self.assertIn('華通', out[1]['原稿對應'])
        self.assertGreater(out[1]['原稿對應分數'], 0.35)


if __name__ == '__main__':
    unittest.main()
