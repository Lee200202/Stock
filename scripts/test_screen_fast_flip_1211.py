"""2026/12/11 管理者：快速翻圖時段讀到的股名不能直接採用（0:59:54–1:00:50 六張底部爆量圖讀錯一半）。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import screen_contracts as sc  # noqa: E402


def ob(t, code):
    return {'sec': sc.to_sec(t), 'code': code}


# 12/11 實際讀取（screen-identify 48703711216 的兩次整段讀取與重讀）
FLIP = [ob('0:59:48', '1519'), ob('0:59:54', '3289'), ob('0:59:54', '3413'), ob('0:59:59', '3231'),
        ob('1:00:03', '3653'), ob('1:00:32', '2303'), ob('1:00:36', '2303')]
LIZHI = [ob('0:47:32', '3529'), ob('0:47:33', '3529'), ob('0:47:38', '6719'), ob('0:47:41', '6719'),
         ob('0:48:38', '6719'), ob('0:48:48', '6719')]
QUIET = [ob('0:15:19', '2308'), ob('0:18:29', '1590'), ob('0:30:58', '7750'), ob('0:31:02', '7750')]


class FastFlip(unittest.TestCase):
    def test_flip_window_found_on_1211(self):
        wins = sc.fast_flip_windows(FLIP + LIZHI + QUIET)
        self.assertEqual(len(wins), 1)
        lo, hi, n = wins[0]
        self.assertLessEqual(lo, sc.to_sec('0:59:48'))
        self.assertGreaterEqual(hi, sc.to_sec('1:00:03'))
        self.assertGreaterEqual(n, 5)

    def test_two_code_conflict_or_normal_pace_is_not_flip(self):
        self.assertEqual(sc.fast_flip_windows(LIZHI), [])   # 力旺／力智 是兩次讀法不同，照「兩次讀到不同股」處理
        self.assertEqual(sc.fast_flip_windows(QUIET), [])
        self.assertEqual(sc.fast_flip_windows([{'sec': None, 'code': '2330'}, {'sec': 5, 'code': ''}]), [])

    def test_mark_keeps_confidence_and_name(self):
        items = [{'sec': sc.to_sec('1:00:36'), 'code': '2303', 'name': '聯電', 'confidence': '清楚', 'note': 'K線圖左上角'},
                 {'sec': sc.to_sec('0:30:58'), 'code': '7750', 'name': '新代', 'confidence': '清楚', 'note': 'x'}]
        sc.mark_fast_flip(items, sc.fast_flip_windows(FLIP))
        self.assertTrue(items[0]['note'].startswith('快速翻圖 0:59:48–'))
        self.assertIn('股名要逐秒核對', items[0]['note'])
        self.assertEqual((items[0]['confidence'], items[0]['name']), ('清楚', '聯電'))
        self.assertEqual(items[1]['note'], 'x')
        sc.mark_fast_flip(items, sc.fast_flip_windows(FLIP))
        self.assertEqual(items[0]['note'].count('快速翻圖'), 1)

    def test_wired_into_read_video_and_review_doc(self):
        root = Path(__file__).resolve().parents[1]
        src = (root / 'scripts/screen_identify.py').read_text(encoding='utf-8')
        self.assertIn('flips = fast_flip_windows(observations)', src)
        doc = (root / 'docs/daily-review/每日複核作業.md').read_text(encoding='utf-8')
        self.assertIn('**快速翻圖**', doc)


if __name__ == '__main__':
    unittest.main()
