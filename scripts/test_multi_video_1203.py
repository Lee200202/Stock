"""2026/12/03 管理者：直播中斷重開，同一天有兩支影片。
逐字稿要兩支各自聽打、都完成後依開播先後接成一份；畫面辨識與複核用同一條時間線。
離線測試：不連 YouTube、Gemini、試算表。執行：python scripts/test_multi_video_1203.py"""
import importlib.util
import os
import sys
import unittest
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'scripts'), str(ROOT / 'scripts' / 'daily_review')]
os.environ.setdefault('GEMINI_API_KEY', 'offline')
spec = importlib.util.spec_from_file_location('multi_transcript', ROOT / 'transcript.py')
t = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = t
with patch.dict(os.environ, {'TRANSCRIPT_CHANNEL': 'classic'}):
    spec.loader.exec_module(t)

import screen_refs as sr  # noqa: E402

DAY = date(2026, 12, 3)
TITLE = '2026/12/03(四)張震  股市盤中家教班'


def at(h, m, s=0):
    return datetime(2026, 12, 3, h, m, s, tzinfo=t.TAIPEI)


def clock(h, m):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return at(h, m)
    return Clock


def part1(**kw):
    a = dict(id='m1IcDSchFik', title=TITLE, date=DAY, duration_sec=1146, started_at=at(10, 1, 58),
             ended_at=at(10, 23, 16), detailed=True)
    a.update(kw)
    return t.Video(**a)


def part2(**kw):
    a = dict(id='sYsxstqXLZw', title=TITLE, date=DAY, duration_sec=2700, started_at=at(10, 26, 56),
             ended_at=at(11, 12), detailed=True)
    a.update(kw)
    return t.Video(**a)


class Order(unittest.TestCase):
    def test_parts_sorted_by_start_time(self):
        self.assertEqual([v.id for v in t.order_parts([part2(), part1()])], ['m1IcDSchFik', 'sYsxstqXLZw'])

    def test_duplicate_ids_kept_once(self):
        self.assertEqual(len(t.order_parts([part1(), part1(), part2()])), 2)

    def test_single_video_text_unchanged(self):
        self.assertEqual(t.join_parts([part1()], ['原稿內容']), '原稿內容')

    def test_two_parts_joined_in_order_with_marker(self):
        text = t.join_parts([part1(), part2()], ['第一支的內容。', '第二支的內容。'])
        self.assertLess(text.index('第一支'), text.index('第二支'))
        self.assertIn('【直播中斷後的第 2 支影片（10:26 開播）】\n第二支', text)

    def test_covered_ids_reads_alias(self):
        row = {t.COL_ID: 'm1IcDSchFik', t.COL_ALIAS: 'm1IcDSchFik,sYsxstqXLZw'}
        self.assertEqual(t.covered_ids(row), {'m1IcDSchFik', 'sYsxstqXLZw'})


class Tick(unittest.TestCase):
    """tick 是取稿的一輪：兩支都好了才聽打，依先後接成一份，影片ID 記第一支、來源別名記全部。"""

    def setUp(self):
        self.row = {}
        self.patches = [
            patch.object(t, 'read_state', side_effect=lambda *a: (None, [], 2 if self.row else None, dict(self.row))),
            patch.object(t, 'datetime', clock(11, 30)),
            patch.object(t, 'gemini_keys', return_value=['k']),
            patch.object(t, 'load_day_vocabulary', return_value=[]),
            patch.object(t, 'load_learned_vocabulary', return_value=([], [])),
            patch.object(t, 'segment_cache_for', return_value={}),
            patch.object(t, 'write_status_log'),
            patch.object(t.work_completion, 'record_completion'),
            patch.object(t, 'YOUTUBE_API_KEY', 'yt'),
        ]
        for p in self.patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in self.patches])
        self.heard = []

        def transcribe(url, duration, cache=None):
            self.heard.append(url)
            return ('第一支內容。' if 'm1Ic' in url else '第二支內容。') * 60
        self.tr = NS(transcribe=transcribe, summary=lambda: 'fixture')
        patch.object(t, 'Transcriber', return_value=self.tr).start()
        self.save = patch.object(t, 'save_transcript').start()
        self.addCleanup(patch.stopall)

    def test_waits_while_second_part_is_live(self):
        live = part2(ended_at=None, duration_sec=0, live_status='live')
        with patch.object(t, 'find_videos', return_value=[part1(), live]):
            with self.assertRaises(t.NotReadyYet) as cm:
                t.tick(object(), DAY, False, {})
        self.assertIn('第 2 支直播中', str(cm.exception))
        self.assertEqual(self.heard, [])
        self.save.assert_not_called()

    def test_both_ready_transcribed_in_order_and_saved_once(self):
        with patch.object(t, 'find_videos', return_value=[part1(), part2()]):
            self.assertTrue(t.tick(object(), DAY, False, {}))
        self.assertEqual([u[-11:] for u in self.heard], ['m1IcDSchFik', 'sYsxstqXLZw'])
        self.save.assert_called_once()
        video, _, text, src = self.save.call_args.args[1:5]
        self.assertEqual(video['id'], 'm1IcDSchFik')
        self.assertEqual(video['aliases'], ['m1IcDSchFik', 'sYsxstqXLZw'])
        self.assertLess(text.index('第一支'), text.index('第二支'))
        self.assertIn('第 2 支影片', text)
        self.assertFalse(self.save.call_args.kwargs['extends'])

    def test_failed_second_part_writes_nothing(self):
        def transcribe(url, duration, cache=None):
            if 'sYsx' in url:
                raise RuntimeError('timeout')
            return '第一支內容。' * 60
        self.tr.transcribe = transcribe
        with patch.object(t, 'find_videos', return_value=[part1(), part2()]):
            with self.assertRaises(t.NotReadyYet):
                t.tick(object(), DAY, False, {})
        self.save.assert_not_called()

    def test_existing_partial_auto_row_is_extended(self):
        # 第 2 支先被寫進去（舊流程或寫入後才出現第 1 支）：補成兩支的完整稿
        self.row = {t.COL_ID: 'sYsxstqXLZw', t.COL_RAW: '第二支內容。' * 60, t.COL_SOURCE: t.SRC_AUTO}
        with patch.object(t, 'find_videos', return_value=[part1(), part2()]):
            self.assertTrue(t.tick(object(), DAY, False, {}))
        self.assertTrue(self.save.call_args.kwargs['extends'])
        self.assertEqual(self.save.call_args.args[1]['aliases'], ['m1IcDSchFik', 'sYsxstqXLZw'])

    def test_complete_row_is_left_alone(self):
        self.row = {t.COL_ID: 'm1IcDSchFik', t.COL_ALIAS: 'm1IcDSchFik,sYsxstqXLZw',
                    t.COL_RAW: '內容。' * 200, t.COL_SOURCE: t.SRC_AUTO}
        with patch.object(t, 'find_videos', return_value=[part1(), part2()]):
            with self.assertRaises(t.Done):
                t.tick(object(), DAY, False, {})
        self.assertEqual(self.heard, [])

    def test_manual_row_never_extended(self):
        self.row = {t.COL_ID: 'sYsxstqXLZw', t.COL_RAW: '人工稿。' * 100, t.COL_SOURCE: t.SRC_MANUAL}
        with patch.object(t, 'find_videos', return_value=[part1(), part2()]) as find:
            with self.assertRaises(t.Done):
                t.tick(object(), DAY, False, {})
        find.assert_not_called()


class SaveGuard(unittest.TestCase):
    def run_save(self, row, aliases, extends):
        ws = NS(append_row=lambda *a, **k: None, batch_update=lambda *a, **k: None)
        with patch.object(t, 'read_state', return_value=(ws, list(t.FULL_HEADER), 2, row)), \
                patch.object(t, 'sheets_retry', side_effect=lambda f, *a, **k: f(*a, **k)) as call:
            t.save_transcript(object(), {'id': 'm1IcDSchFik', 'title': TITLE, 'aliases': aliases},
                              '2026/12/03', '內容。' * 100, t.SRC_AUTO, extends=extends)
            return call.call_args

    def test_full_row_blocks_plain_rewrite(self):
        row = {t.COL_ID: 'sYsxstqXLZw', t.COL_RAW: '舊稿。' * 100, t.COL_SOURCE: t.SRC_AUTO}
        with self.assertRaises(t.Done):
            self.run_save(row, ['m1IcDSchFik'], extends=False)

    def test_extension_appends_with_alias(self):
        row = {t.COL_ID: 'sYsxstqXLZw', t.COL_RAW: '舊稿。' * 100, t.COL_SOURCE: t.SRC_AUTO}
        args = self.run_save(row, ['m1IcDSchFik', 'sYsxstqXLZw'], extends=True)
        values = args.args[1]
        self.assertIn('m1IcDSchFik,sYsxstqXLZw', values)
        self.assertEqual(values[t.FULL_HEADER.index(t.COL_ID)], 'm1IcDSchFik')


def screen_row(part, time, said, note='scene=chart'):
    return {'時間': time, '講者原話': said, '影片ID': 'p%d' % part,
            '說明': (f'影片=第{part}支；' if part else '') + note}


class ScreenTimeline(unittest.TestCase):
    RAW = ('第一支影片開頭先講大盤。這一檔股票跌多深。' * 3 + '\n【直播中斷後的第 2 支影片（10:26 開播）】\n'
           + '第二支影片講記憶體族群。群聯碰到季線了沒。' * 3)

    def test_part_and_time_key(self):
        r = screen_row(2, '0:05:12', 'x')
        self.assertEqual(sr.part_of(r), 2)
        self.assertEqual(sr.part_of(screen_row(0, '0:05:12', 'x')), 1)
        self.assertTrue(sr.match_time(r, '第2支 0:05:12'))
        self.assertFalse(sr.match_time(r, '第1支 0:05:12'))
        self.assertTrue(sr.match_time(r, '0:05:12'))

    def test_timeline_labels_and_order(self):
        rows = [screen_row(2, '0:01:00', '群聯碰到季線了沒'), screen_row(1, '0:10:00', '這一檔股票跌多深'),
                screen_row(1, '0:02:00', '第一支影片開頭先講大盤'), screen_row(2, '0:20:00', '第二支影片講記憶體族群'),
                screen_row(1, '0:15:00', '這一檔股票跌多深')]
        out = sr.attach_transcript(rows, self.RAW)
        self.assertEqual([(r['影片'], r['時間']) for r in out],
                         [('第1支', '0:02:00'), ('第1支', '0:10:00'), ('第1支', '0:15:00'),
                          ('第2支', '0:01:00'), ('第2支', '0:20:00')])
        # 第 2 支的全天時間接在第 1 支之後（第 1 支長度用最後一列 0:15:00 × 1.05 估）
        self.assertEqual(out[3]['全天時間'], '0:16:45')
        self.assertIn('群聯', out[3]['原稿對應'])

    def test_single_video_rows_unchanged(self):
        rows = [screen_row(0, '0:01:00', '這一檔股票跌多深')]
        out = sr.attach_transcript(rows, self.RAW)
        self.assertNotIn('影片', out[0])
        self.assertNotIn('全天時間', out[0])


if __name__ == '__main__':
    unittest.main()
