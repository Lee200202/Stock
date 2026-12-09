"""暫時（2026/12/09 驗收用，跑完即刪）：唯讀重播畫面辨識比對。
把最近幾天「畫面辨識」每一列當成還沒處理（待核對），用現在網站上的分類跑 screen_crosscheck_plan，
和雲端複核／管理者實際標的狀態並列。不寫任何試算表。"""
import sys
from collections import Counter
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline'))
sys.path.insert(0, str(ROOT / 'scripts' / 'daily_review'))
import common  # noqa: F401,E402
import pipeline as pl  # noqa: E402

DAYS = sys.argv[1:] or ['2026/12/01', '2026/12/02', '2026/12/03', '2026/12/04', '2026/12/07', '2026/12/08', '2026/12/09']
log = common.open_log(ensure_tabs=False)
head, rows = common.rows_of(log.worksheet('畫面辨識'))
ss = pl.open_sheets()
tally = Counter()
for day in DAYS:
    pub = pl.prior_published_rows(ss, day) or []
    signals = {k: [] for k in pl.SIGNAL_CATEGORIES}
    for r in pub:
        signals.setdefault(r['_cat'], []).append({'code': r['code'], 'name': r['name'], '_date': day})
    today = [dict(r, _row=i) for i, r in enumerate(rows, 2) if pl.norm_date(r.get('日期')) == day]
    actual = {r['_row']: (r.get('狀態', ''), r.get('處理說明', '')) for r in today}
    as_new = [dict(r, 狀態='待核對') for r in today]
    plan = pl.screen_crosscheck_plan(as_new, signals, day)
    print(f'\n=== {day}　畫面辨識 {len(today)} 列、會比對的清楚時刻 {len(plan)} 列、網站公開 {len(pub)} 檔')
    for row, state, note in plan:
        was, how = actual[row]
        agree = ('一致' if (state == '網站已有') == (was in ('網站已有', '已上網站')) else '不同')
        tally[(state, was, agree)] += 1
        print(f'  [{agree}] 比對={state}｜實際={was}｜{note[:110]}｜實際說明：{how[:70]}')
print('\n=== 統計（比對結果, 實際狀態, 是否同向）')
for k, n in sorted(tally.items()):
    print(' ', k, n)
