"""2027/01/02 管理者（東元、大江）：超過 30 個交易日沒被提到，紀錄上的部位確定離場；之後要明講持有才重新納入。

- 第 30 個交易日仍算在內；第 31 個交易日起不算「紀錄上持有」。
- 只被點名或看線圖（美律、瑞鼎 12/31）→ 觀望注意；明講「我有、沒有賣」（大江 12/31）→ 會員持股。
- 從來沒有部位紀錄的股票照舊（10/28 裁示），不因這條改列會員持股。
"""
import contextlib
import io
import os
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline'))
os.environ.setdefault('SPREADSHEET_ID', 'offline')
os.environ.setdefault('GEMINI_API_KEY', 'offline')
with contextlib.redirect_stdout(io.StringIO()):
    import pipeline as p  # noqa: E402

DAYS = []
_d = date(2026, 9, 1)
while len(DAYS) < 90:
    if _d.weekday() < 5:
        DAYS.append(_d.strftime('%Y/%m/%d'))
    _d += timedelta(days=1)
HEAD = ['日期', '股票名稱', '代號', '方向', '來源影片ID', '理由摘錄']


class Sheet:
    def __init__(self, rows):
        self.rows = rows

    def get_all_values(self):
        return self.rows


class Book:
    def __init__(self, trades=(), holds=()):
        self.tabs = {'操作紀錄': Sheet([HEAD] + [[DAYS[n], '測試股', '9999', kind, 'V', '理由'] for n, kind in trades]),
                     '會員持股': Sheet([['日期', '股票名稱', '代號']] + [[DAYS[n], '測試股', '9999'] for n in holds]),
                     '會員簡訊': Sheet([['文章ID', '發文時間', '解析明細']]),
                     '每日績效': Sheet([['日期']] + [[d] for d in DAYS])}

    def worksheet(self, name):
        return self.tabs[name]


class LapseTest(unittest.TestCase):
    def setUp(self):
        for patcher in (patch.dict(p._HOLD_REVIVE_CACHE, {'days': 30}),
                        patch.dict(p._VERDICT_RECORDS, {'readable': True, 'lapsed': {}})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def read(self, book, n):
        with contextlib.redirect_stdout(io.StringIO()):
            known, _, opened = p._verdict_known(book, DAYS[n], with_open=True)
        return '9999' in opened, '9999' in p._VERDICT_RECORDS['lapsed'], known

    def test_boundary(self):
        book = Book([(0, '買入'), (5, '觀望注意')])
        self.assertEqual(self.read(book, 35)[:2], (True, False))
        opened, lapsed, known = self.read(book, 36)
        self.assertEqual((opened, lapsed), (False, True))
        self.assertTrue(any('視為離場' in x for x in known['9999']))

    def test_avoid_is_not_a_mention(self):
        self.assertEqual(self.read(Book([(0, '買入'), (20, '觀望不碰')]), 31)[:2], (False, True))

    def test_plain_mention_after_lapse_does_not_reopen(self):
        # 瑞鼎：9/30 買入、10/29 後隔 42 個交易日才被點名，隔天仍是已離場；明講持有才重新納入
        self.assertEqual(self.read(Book([(0, '買入'), (5, '觀望注意'), (45, '觀望注意')]), 46)[:2], (False, True))
        self.assertEqual(self.read(Book([(0, '買入'), (5, '觀望注意'), (45, '觀望注意'), (46, '買入')]), 47)[:2], (True, False))
        self.assertEqual(self.read(Book([(0, '買入'), (5, '觀望注意')], holds=[45]), 46)[:2], (True, False))

    def test_holding_row_only(self):
        self.assertEqual(self.read(Book(holds=[0, 6]), 80)[:2], (False, True))
        self.assertEqual(self.read(Book(holds=[0, 6, 78]), 80)[:2], (True, False))

    def test_sold_or_never_held_is_not_lapsed(self):
        self.assertEqual(self.read(Book([(0, '買入'), (5, '賣出')]), 80)[:2], (False, False))
        self.assertEqual(self.read(Book([(0, '觀望注意')]), 80)[:2], (False, False))

    def test_today_rows_do_not_count(self):
        self.assertEqual(self.read(Book([(0, '買入'), (40, '觀望注意')]), 40)[:2], (False, True))

    def test_calendar_uses_actual_trading_days(self):
        self.assertEqual(p.trading_days_after('2026/10/22', '2026/10/27', ['2026/10/22', '2026/10/27']), 1)   # 10/23 颱風、10/26 補假
        self.assertEqual(p.trading_days_after('2026/12/31', '2027/01/05', ['2026/12/31']), 2)                # 元旦休市，之後查休市表

    def test_backend_setting(self):
        for info, want in (({'trackerDays': {'revive': 45}}, 45), ({'build': 'old'}, 30), ({'trackerDays': {'revive': 999}}, 30)):
            with patch.dict(p._HOLD_REVIVE_CACHE, {'days': 0}), patch.dict(p._PING_SESSION, {'info': info}):
                self.assertEqual(p.hold_revive_days(), want)


class VerdictTest(unittest.TestCase):
    def decide(self, raw, answer, category='holdings', opened=False, lapsed=True):
        sig = {category: [{'name': '甲公司', 'code': '1111', 'reason': '候選', '_date': '2026/12/31'}]}
        with contextlib.ExitStack() as stack, contextlib.redirect_stdout(io.StringIO()):
            stack.enter_context(patch.dict(p._VERDICT_RECORDS, {'lapsed': {'1111': '事實'} if lapsed else {}}))
            for name, value in {
                '_CODE_MAP': {'1111': '甲公司'}, '_verdict_known': lambda *a, **k: ({}, set(), {'1111': '甲公司'} if opened else {}),
                '_verdict_cache': lambda *a, **k: {}, '_own_segments': lambda *a, **k: [raw],
                '_verdict_mark': lambda *a, **k: ([{'text': raw}], raw), '_audit_direct_verdicts': lambda *a, **k: [],
                '_ask_verdicts': lambda *a, **k: {'1111': answer}, 'budget_left': lambda: 9999, 'GEMINI_KEYS': ['offline'],
            }.items():
                stack.enter_context(patch.object(p, name, value))
            snap = p._class_snapshot(sig)
            return p._adjudicate_classes(None, sig, raw, '2026/12/31', snap, snap, 'on')['_verdicts']['1111']

    HELD = '甲公司我有啊，我又沒有賣。'
    HELD_ANSWER = {'about_itself': True, 'holding_now': True, 'quotes': {'holding_now': [HELD]}}
    CHART = '甲公司你看，均線已經綁在一起，開始往上。'
    CHART_ANSWER = {'about_itself': True, 'now': 'positive', 'entry_for_new': 'none', 'selection_intent': 'positive_candidate',
                    'quotes': {'stance': [CHART]}}

    def test_explicit_holding_reenters(self):
        for category in ('holdings', 'watch_watch'):
            v = self.decide(self.HELD, self.HELD_ANSWER, category)
            self.assertEqual(v['cls'], 'holdings', v)
            self.assertTrue(v['reopened'])

    def test_named_or_chart_only_is_not_holding(self):
        v = self.decide(self.CHART, self.CHART_ANSWER)
        self.assertNotEqual(v['cls'], 'holdings', v)
        self.assertFalse(v.get('reopened'))

    def test_never_held_keeps_old_ruling(self):
        v = self.decide(self.HELD, self.HELD_ANSWER, 'watch_watch', lapsed=False)
        self.assertNotEqual(v['cls'], 'holdings', v)


if __name__ == '__main__':
    unittest.main()
