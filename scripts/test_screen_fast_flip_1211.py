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


def item(t, code, name, conf='模糊', note=''):
    return {'sec': sc.to_sec(t), 'time': t, 'code': code, 'name': name, 'confidence': conf, 'note': note, 'said': ''}


def seg(a, b, code, official, conf='清楚', status='code_only'):
    return {'start': sc.to_sec(a), 'end': sc.to_sec(b), 'code': code, 'official': official, 'name': '?',
            'confidence': conf, 'status': status, 'scene': 'chart', 'anchor': '有沒有底部爆量 有'}


# 12/11 唯讀實測（screen-identify 48710122546、48710125555）的標題列重讀結果
FLIP_SEGS = [seg('0:59:52', '0:59:52', '7750', '新代'), seg('0:59:53', '0:59:57', '3289', '宜特'),
             seg('0:59:58', '1:00:01', '6235', '華孚'), seg('1:00:02', '1:00:08', '8069', '元太'),
             seg('1:00:09', '1:00:12', '1565', '精華', status='verified'), seg('1:00:13', '1:00:31', '9958', '世紀鋼', status='verified'),
             seg('1:00:32', '1:00:50', '2303', '聯電', status='verified')]
LIZHI_SEGS = [seg('0:47:10', '0:47:41', '2376', '技嘉', status='verified'), seg('0:47:42', '0:49:10', '6719', '力智', status='verified')]


class TitleReread(unittest.TestCase):
    def test_windows_flip_first_then_conflicts(self):
        flips = sc.fast_flip_windows(FLIP)
        items = [item('0:47:33', '3529', '力旺', note='整段與重讀讀到不同股：3529／6719，不採多數；'),
                 item('0:48:38', '6719', '力智', note='整段與重讀讀到不同股：2409／6719，不採多數；'),
                 item('0:30:58', '7750', '新代', '清楚')]
        wins = sc.reread_windows(items, flips)
        self.assertEqual(len(wins), 3)                               # 每段最長 90 秒：力智兩次衝突分兩段
        self.assertLessEqual(wins[0][0], sc.to_sec('0:47:13'))
        self.assertGreaterEqual(wins[1][1], sc.to_sec('0:49:18'))
        self.assertLessEqual(wins[2][0], sc.to_sec('0:59:38'))
        self.assertGreaterEqual(wins[2][1], sc.to_sec('1:00:45'))   # 涵蓋精華、世紀鋼、聯電
        self.assertTrue(all(b - a <= sc.TITLE_MAX_LEN for a, b in wins))
        self.assertEqual(len(sc.reread_windows(items, flips, limit=1)), 1)
        self.assertEqual(sc.reread_windows(items, flips, limit=1)[0][0], wins[2][0])   # 快速翻圖優先

    def test_flip_rows_fixed_and_missing_charts_added(self):
        items = [item('0:59:48', '1519', '華城'), item('0:59:54', '3289', '亞特'), item('0:59:54', '3413', '京鼎'),
                 item('0:59:59', '3231', '緯創'), item('1:00:03', '3653', '健策'), item('1:00:36', '2303', '聯電', '清楚')]
        out = sc.apply_title_reread(items, (sc.to_sec('0:59:38'), sc.to_sec('1:00:46')), FLIP_SEGS)
        clear = {(r['code'], r['name']) for r in out if r['confidence'] == '清楚'}
        for want in [('3289', '宜特'), ('6235', '華孚'), ('8069', '元太'), ('1565', '精華'), ('9958', '世紀鋼'), ('2303', '聯電')]:
            self.assertIn(want, clear)
        wrong = {r['code'] for r in out if '畫面沒有' in r['note']}
        self.assertEqual(wrong, {'1519', '3413', '3231', '3653'})
        self.assertTrue(all(r['confidence'] == '模糊' for r in out if r['code'] in wrong))
        self.assertEqual([r['sec'] for r in out], sorted(r['sec'] for r in out))

    def test_lizhi_conflict_resolved(self):
        items = [item('0:47:33', '3529', '力旺', note='整段與重讀讀到不同股：3529／6719，不採多數；'),
                 item('0:48:38', '6719', '力智', note='整段與重讀讀到不同股：2409／6719，不採多數；')]
        out = sc.apply_title_reread(items, (sc.to_sec('0:47:13'), sc.to_sec('0:49:18')), LIZHI_SEGS)
        by = {r['code']: r for r in out}
        self.assertEqual(by['6719']['confidence'], '清楚')
        self.assertIn('確認 力智 6719', by['6719']['note'])
        self.assertEqual(by['3529']['confidence'], '模糊')
        self.assertIn('畫面沒有 力旺 3529', by['3529']['note'])
        self.assertIn('2376', by)                      # 技嘉補一列（之後依原稿是否說出名稱照常處理）

    def test_blurry_or_unlisted_segments_change_nothing(self):
        items = [item('0:47:33', '3529', '力旺')]
        same = sc.apply_title_reread(items, (2800, 2950), [seg('0:47:42', '0:49:10', '6719', '力智', conf='模糊'),
                                                           seg('0:47:42', '0:49:10', '9999', '', status='unverified')])
        self.assertEqual(same, items)

    def test_wired_with_switch(self):
        root = Path(__file__).resolve().parents[1]
        src = (root / 'scripts/screen_identify.py').read_text(encoding='utf-8')
        self.assertIn("items = title_reread(reader, url, items, flips, code_names, video.duration_sec, tag)", src)
        self.assertIn("SCREEN_TITLE_REREAD", src)
        self.assertIn("os.environ.get('SCREEN_TITLE_REREAD', 'off').strip().lower() == 'on'", src)   # 12/11 正式流程兩次實測都失敗：預設關閉
        self.assertIn("fps=2.0, resolution='medium'", src)
        self.assertEqual(sc.TITLE_MAX_LEN, 90)


if __name__ == '__main__':
    unittest.main()
