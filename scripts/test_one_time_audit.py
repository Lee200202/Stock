"""2026/12/08 一次性程式盤點與每週提醒（純函式，不連網）。"""
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'scripts' / 'weekly_review'))
import one_time_audit as ota  # noqa: E402
import notify  # noqa: E402

M = ota.MARK
files = {
    'scripts/fix_1205_tsmc.py': f'"""{M}：12/05 台積電補列"""\nprint(1)\n',
    'public-site/gas-source/Cachebuilder.gs': f'function a() {{}}\n/** {M}：9/24 補缺口 */\nfunction b() {{}}\n',
    'docs/規則.md': f'標記寫「{M}」\n',                       # 文件不算
    'scripts/test_x.py': f'# {M}\n',                            # 測試不算
    'scripts/one_time_audit.py': f'MARK = "{M}"\n',             # 自己不算
    'pipeline/pipeline.py': 'print("一次性")\n',                # 沒有完整標記
}
hits = ota.marked_lines(files)
assert [(p, n) for p, n, _ in hits] == [('public-site/gas-source/Cachebuilder.gs', 2), ('scripts/fix_1205_tsmc.py', 1)], hits

items = [{'path': 'a.py', 'line': 1, 'since': date(2026, 11, 30)},
         {'path': 'b.py', 'line': 1, 'since': date(2026, 12, 1)},
         {'path': 'c.py', 'line': 1, 'since': date(2026, 12, 5)}]
assert [x['path'] for x in ota.overdue(items, date(2026, 12, 8))] == ['a.py', 'b.py'], '滿 7 天就列出'

card = notify.build_card('2026/12/11', {'merged': True}, {}, {}, {'checks': []}, [], one_time=items[:2])
ask = [a for a in card['asks'] if '一次性程式' in a['question']]
assert ask and ask[0]['options'][0] == '刪除這些一次性程式' and 'a.py' in ask[0]['context'], card['asks']
assert [x['path'] for x in card['oneTime']] == ['a.py', 'b.py']
card = notify.build_card('2026/12/11', {'merged': True}, {}, {}, {'checks': []}, [])
assert not any('一次性程式' in a['question'] for a in card['asks']) and card['oneTime'] == [], '沒有就不問'

# 目前 repo 裡不該有過期的一次性標記（今天清完）
_, late = ota.scan(7)
assert all(x['path'] != 'scripts/one_time_audit.py' for x in late)
print('12/08 一次性程式：標記盤點、7 天提醒、每週卡片提問 通過')
