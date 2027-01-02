"""2027/01/02 管理者：12/28 聖暉應為買入。

講者用「小額資金會員買X，大額資金會員買Y」報當天已帶會員買進的股票，同一句前面有今天的時段。
擷取本來判成買入，卻因為模型沒填時間被退回歷史回顧，再變成觀望注意。
補列工具（apply_source_review）同時支援「成交句與價位分開講」，但一定要有管理者逐檔裁示。
"""
import contextlib
import io
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline'))
sys.path.insert(0, str(ROOT / 'scripts'))
os.environ.setdefault('SPREADSHEET_ID', 'offline')
os.environ.setdefault('GEMINI_API_KEY', 'offline')
with contextlib.redirect_stdout(io.StringIO()):
    import pipeline as p  # noqa: E402
    import apply_source_review as sr  # noqa: E402

A, B = '今天天氣不錯，大家早安。', '好，我們等一下再講下一段。'
TIER = '聖輝，早上在下跌這一邊的時候，9點多，我有沒有跟你講，我兩種會員，小額資金會員買金元電，大額資金會員買聖輝。'
PRICE = '因為我們之前有操作過聖輝嘛，賣970幾的，現在跌回來700塊錢附近買進，有什麼不好買的？'


class TierBuyTest(unittest.TestCase):
    def hits(self, text, name='聖輝'):
        return p.explicit_today_trades(A + text + B, {name}, 'buy')

    def test_both_members_are_bought(self):
        for name in ('聖輝', '金元電'):
            self.assertEqual(self.hits(TIER, name), [TIER])
        self.assertTrue(p._decisive_trade_hit(TIER, 'buy'))

    def test_other_days_conditions_and_denials_do_not_count(self):
        for text in ('昨天早上我有跟你講，大額資金會員買聖輝。', '早上我有跟你講，禮拜四大額資金會員買聖輝。',
                     '早上我有跟你講，如果跌下來，大額資金會員買聖輝。', '今天我沒有叫大額資金會員買聖輝。',
                     '今天我準備叫大額資金會員買聖輝。', '大額資金會員買聖輝。', '今天大盤跌，大額資金會員不買聖輝。'):
            with self.subTest(text=text):
                self.assertFalse([h for h in self.hits(text) if p._decisive_trade_hit(h, 'buy')])

    def test_history_row_is_restored_to_buy(self):
        for cat in ('history', 'watch_watch'):
            signals = {c: [] for c in p.SIGNAL_CATEGORIES + ('history', 'ignored', 'uncertain')}
            signals[cat] = [{'name': '聖輝', 'code': '5536', 'reason': '大額資金會員買進。', 'evidence': []}]
            with contextlib.redirect_stdout(io.StringIO()):
                p.enforce_explicit_trades(signals, A + TIER + B)
            self.assertEqual([r['code'] for r in signals['buy']], ['5536'])
            self.assertEqual(signals[cat], [])


class TradeToolTest(unittest.TestCase):
    PLAN = {'date': '2026/12/28', 'video_id': 'V'}

    def item(self, **review):
        base = {'actor_and_time_reviewed': True, 'authorization': '管理者', 'event_date': '2026/12/28', 'price': '700',
                'price_quote': PRICE, 'trade_quote': TIER, 'spoken_name': '聖輝', 'manager_ruling': '12/28 聖暉應改成買入'}
        return {'action': 'insert', 'category': 'buy', 'code': '5536', 'name': '聖暉*', 'quotes': [TIER, PRICE], 'trade_review': dict(base, **review)}

    def test_accepts_ruled_member_trade(self):
        self.assertEqual(sr.reviewed_trade_problems(self.item(), self.PLAN), [])

    def test_watch_row_replaced_by_buy_in_same_sheet(self):
        head = ['日期', '股票名稱', '代號', '方向', '理由摘錄', '來源影片ID']
        plan = dict(self.PLAN, items=[{'code': '5536', 'category': 'watch_watch', 'action': 'delete'},
                                      {'code': '5536', 'category': 'buy', 'action': 'insert', 'text': '新'}])
        row = lambda kind, text: ['2026/12/28', '聖暉*', '5536', kind, text, 'V']
        tables = {'操作紀錄': [head, row('買入', '新')], '會員持股': [head]}
        sr.verify_final(tables, plan)
        with self.assertRaises(ValueError):
            sr.verify_final({'操作紀錄': [head, row('買入', '新'), row('觀望注意', '舊')], '會員持股': [head]}, plan)

    def test_approximate_price_is_recorded_as_unstated(self):
        # 12/28 京元電子：只說「150幾」，當天最低 152.5；填 150 會抓到 12/16 的價格
        quote = '我現在150幾買進。'
        item = self.item(spoken_name='金元電', price='未說明', price_quote=quote)
        item['quotes'] = [TIER, quote]
        self.assertEqual(sr.reviewed_trade_problems(item, self.PLAN), [])
        for bad in ({'price': '150'}, {'manager_ruling': ''}):
            broken = dict(item, trade_review=dict(item['trade_review'], **bad))
            self.assertTrue(sr.reviewed_trade_problems(broken, self.PLAN), bad)
        # 講了確切價位就要照寫，不能用「未說明」帶過
        self.assertTrue(sr.reviewed_trade_problems(self.item(price='未說明', price_quote='我在700塊買進。'), self.PLAN))

    def test_refuses_anything_unproven(self):
        for bad in ({'manager_ruling': ''}, {'spoken_name': '漢唐'}, {'trade_quote': '大額資金會員買聖輝。'}, {'price': '795'},
                    {'event_date': '2026/12/29'}, {'trade_quote': None}, {'price_quote': '聖輝在700塊錢附近。'},
                    {'trade_quote': '早上我說，如果跌，大額資金會員買聖輝。'}):
            with self.subTest(bad=bad):
                self.assertTrue(sr.reviewed_trade_problems(self.item(**bad), self.PLAN))


if __name__ == '__main__':
    unittest.main()
