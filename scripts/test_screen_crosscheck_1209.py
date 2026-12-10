"""2026/12/09 管理者：畫面辨識和聽打同時開跑，結果納入 pipeline 分類裁決後的比對。

一致（畫面清楚顯示的那一檔今天已列公開分類）→ 只寫說明、狀態留「待核對」；不一致 → 不自動加，「待你決定」並提出「是否需要納入」。
等畫面辨識：只有今天、還沒到 11:30、最多 8 分鐘；等不到照常往下，不和 11:40 雲端複核撞期。
"""
import os
import sys
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, create_autospec

import gspread

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault('SPREADSHEET_ID', 'test')
os.environ.setdefault('GEMINI_API_KEY', 'AIzaSyDUMMY_local_import_only_0000000000')
sys.path.insert(0, str(ROOT / 'pipeline'))
sys.path.insert(0, str(ROOT / 'scripts'))
import pipeline as pl  # noqa: E402

DAY = '2026/12/09'
HEAD = ['建立時間', '日期', '影片ID', '時間', '講者原話', '畫面股名', '代號', '把握', '說明', '狀態', '處理說明']


def row(n, at, name, code, sure='清楚', state='待核對', note='scene=chart', day=DAY):
    return dict(zip(HEAD, ['', day, 'v', at, '這檔你看', name, code, sure, note, state, '']), _row=n)


def signals():
    return {'watch_watch': [{'code': '7750', 'name': '新代'}],
            'holdings': [{'code': '2330', 'name': '台積電', '_date': '2026/12/08'}],
            'uncertain': [{'code': '3037', 'name': '欣興'}]}


class Plan(unittest.TestCase):
    def test_consistent_inconsistent_and_untouched(self):
        rows = [row(2, '0:10:00', '新代', '7750'),
                row(3, '0:20:00', '欣興', '3037'),
                row(4, '0:30:00', '景碩', '3189', note='影片=第2支；scene=chart'),
                row(5, '0:40:00', '台積電', '2330'),                 # 列在別天的持股不算今天已列
                row(6, '0:50:00', '群聯', '8299', sure='模糊'),      # 模糊不動
                row(7, '0:55:00', '宜鼎', '5289', state='已上網站'),  # 雲端複核處理過的不碰
                row(8, '', '', '', sure='', state='無'),               # 整天一列的標記不動
                row(9, '0:10:00', '新代', '7750', day='2026/12/08')]   # 別天不動
        plan = {r: (s, n) for r, s, n in pl.screen_crosscheck_plan(rows, signals(), DAY)}
        self.assertEqual(sorted(plan), [2, 3, 4, 5])
        self.assertEqual(plan[2][0], '待核對')   # 2026/12/09 管理者：一致只寫說明，畫面和原話是否同一檔由雲端複核核對
        self.assertIn('待雲端複核核對', plan[2][1])
        self.assertIn('今天已列觀望注意', plan[2][1])
        self.assertEqual(plan[3][0], '待你決定')
        self.assertIn('目前在待確認（不公開）', plan[3][1])
        self.assertIn('這檔是否需要納入', plan[3][1])
        self.assertIn('第2支 0:30:00', plan[4][1])
        self.assertIn('原稿判讀沒有列這一檔', plan[4][1])
        self.assertEqual(plan[5][0], '待你決定')

    def test_plan_never_changes_signals(self):
        s = signals()
        before = repr(s)
        pl.screen_crosscheck_plan([row(2, '0:20:00', '景碩', '3189')], s, DAY)
        self.assertEqual(repr(s), before)


class Wait(unittest.TestCase):
    def test_wait_rules(self):
        at = lambda hm: datetime.strptime(f'{DAY} {hm}', '%Y/%m/%d %H:%M').replace(tzinfo=pl.TAIPEI)
        now = time.time()
        self.assertFalse(pl._screen_wait_over(DAY, now, at('11:12')))
        self.assertTrue(pl._screen_wait_over(DAY, now, at('11:30')))          # 到 11:30 就不等
        self.assertTrue(pl._screen_wait_over(DAY, now - 481, at('11:12')))    # 等滿 8 分鐘
        self.assertTrue(pl._screen_wait_over('2026/12/08', now, at('11:12')))  # 重跑別天不等

    def ws_with(self, batches):
        ws = MagicMock()
        ws.get_all_values.side_effect = batches
        book = MagicMock()
        book.worksheet.return_value = ws
        # 2026/12/10：以前整個用 MagicMock，ss.client.open_by_key 在真的 gspread 不存在也會過。
        # 這裡用真的 gspread 型別：ss.client 是 HTTPClient，開別本試算表要用記下的 Client。
        http = gspread.http_client.HTTPClient(auth=None, session=MagicMock())
        ss = gspread.Spreadsheet.__new__(gspread.Spreadsheet)
        ss.client, ss._properties = http, {'id': 'main'}
        client = create_autospec(gspread.Client, instance=True)
        client.open_by_key.return_value = book
        old = pl.main_volumes._STATE['client']
        self.addCleanup(pl.main_volumes._STATE.__setitem__, 'client', old)
        pl.main_volumes.remember(client)
        self.client = client
        return ss, ws

    def test_waits_until_rows_then_writes_status_and_note(self):
        empty = [HEAD]
        ready = [HEAD, [r for r in list(row(2, '0:20:00', '景碩', '3189').values())[:-1]]]
        ss, ws = self.ws_with([empty, ready])
        naps = []
        old = pl._screen_wait_over
        pl._screen_wait_over = lambda *a, **k: False
        os.environ['REVIEW_LOG_ID'] = 'log'
        try:
            plan = pl.screen_crosscheck(ss, signals(), DAY, sleep=naps.append)
        finally:
            pl._screen_wait_over = old
            os.environ.pop('REVIEW_LOG_ID')
        self.client.open_by_key.assert_called_once_with('log')
        self.assertEqual(naps, [pl.SCREEN_POLL_SECONDS])
        self.assertEqual(plan[0][1], '待你決定')
        cells = ws.update_cells.call_args[0][0]
        self.assertEqual([(c.row, c.col, c.value) for c in cells][0], (2, HEAD.index('狀態') + 1, '待你決定'))
        self.assertEqual(cells[1].col, HEAD.index('處理說明') + 1)

    def test_gives_up_and_never_raises(self):
        ss, ws = self.ws_with([[HEAD]])
        old = pl._screen_wait_over
        pl._screen_wait_over = lambda *a, **k: True
        os.environ['REVIEW_LOG_ID'] = 'log'
        try:
            self.assertEqual(pl.screen_crosscheck(ss, signals(), DAY, sleep=lambda s: None), [])
            self.client.open_by_key.side_effect = RuntimeError('boom')
            self.assertEqual(pl.screen_crosscheck(ss, signals(), DAY), [])
        finally:
            pl._screen_wait_over = old
            os.environ.pop('REVIEW_LOG_ID')
        ws.update_cells.assert_not_called()


if __name__ == '__main__':
    unittest.main()
