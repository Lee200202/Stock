"""2026/12/04 管理者：每週檢討只檢討這一週，保留日（其他週的答案日）分成另一支抽樣。

12/04 的週檢討把本週 12/02、12/04 與保留日 11/27、11/23 排在同一條重播裡，遇到 Google 503 連續重試，
兩個多小時還沒寫回本週的結論。改成：
- pipeline-weekly.yml 只重播本週重播日（--only 本週），決定合併；
- pipeline-weekly-holdout.yml 在週檢討結束後（workflow_run）只重播保留日（--only 保留日），對照組是合併前的 main，
  結果另寫「每週檢討」（階段：保留日抽樣）與另一張 LINE 卡，有退步時問管理者是否還原。
"""
import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts' / 'weekly_review'))
import workflow_steps as ws  # noqa: E402
import notify  # noqa: E402

GATE = {'replay_days': ['2026/12/02', '2026/12/04'], 'holdout_days': ['2026/11/27', '2026/11/23']}


def wf(name):
    return yaml.safe_load((ROOT / '.github' / 'workflows' / name).read_text(encoding='utf-8'))


def run_lines(doc):
    return '\n'.join(str(s.get('run', '')) for job in doc['jobs'].values() for s in job['steps'])


class A_ReplayDays(unittest.TestCase):
    def test_weekly_replays_only_this_week(self):
        self.assertEqual(ws.replay_days(GATE, '本週'), [('本週', '2026/12/02'), ('本週', '2026/12/04')])

    def test_holdout_replays_only_holdout_days(self):
        self.assertEqual(ws.replay_days(GATE, '保留日'), [('保留日', '2026/11/27'), ('保留日', '2026/11/23')])

    def test_no_filter_keeps_old_order(self):
        self.assertEqual([d for _, d in ws.replay_days(GATE)], GATE['replay_days'] + GATE['holdout_days'])


class B_Workflows(unittest.TestCase):
    def test_weekly_workflow_has_no_holdout_replay(self):
        text = run_lines(wf('pipeline-weekly.yml'))
        self.assertIn('workflow_steps.py replay .weekly/gate.json .weekly/replays.json --only 本週', text)
        self.assertNotIn('--only 保留日', text)

    def test_holdout_workflow_runs_after_weekly_and_only_holdouts(self):
        doc = wf('pipeline-weekly-holdout.yml')
        on = doc.get('on') or doc.get(True)          # PyYAML 把 on 讀成 True
        self.assertEqual(on['workflow_run']['workflows'], ['pipeline-weekly'])
        self.assertIn('workflow_dispatch', on)
        text = run_lines(doc)
        self.assertIn('--only 保留日 --base "$BASE"', text)
        self.assertNotIn('--only 本週', text)
        self.assertNotIn('git push', text)            # 抽樣不合併、不還原
        self.assertEqual(doc['permissions'], {'contents': 'read'})
        self.assertEqual(doc['concurrency']['group'], wf('pipeline-weekly.yml')['concurrency']['group'])

    def test_holdout_uses_current_tools_on_branch_code(self):
        # 分支程式重播，但週檢討工具要用工作流程所在的版本（舊分支沒有 --only，會把本週也再重播一次）
        text = run_lines(wf('pipeline-weekly-holdout.yml'))
        self.assertLess(text.index('git checkout -q "$HEAD_SHA"'), text.index('git checkout -q "$GITHUB_SHA" -- scripts/weekly_review/'))


def rep(date, ok, exit_code=0, infra=False, misses=(), new=()):
    return {'role': '保留日', 'date': date, 'ok': ok, 'exit_code': exit_code, 'infra': infra, 'errors': 0,
            'requests': 30, 'misses': list(misses), 'new_misses': list(new)}


class C_HoldoutResult(unittest.TestCase):
    def test_all_pass(self):
        rows, verdict = ws.holdout_rows({'results': [rep('2026/11/27', True), rep('2026/11/23', True, 2, misses=['✗ x'])]}, True)
        self.assertEqual(verdict, '保留日沒有退步')
        self.assertEqual(rows[1]['result'], '通過（不符只是單次變異或合併前的 main 也有）')

    def test_regression_after_merge_asks_admin(self):
        replays = {'results': [rep('2026/11/27', False, 2, misses=['✗ 群聯'], new=['✗ 群聯'])], 'requests': 30}
        rows, verdict = ws.holdout_rows(replays, True)
        self.assertIn('保留日有退步', verdict)
        self.assertIn('還原', verdict)
        card = notify.build_holdout_card('2026/12/04', {'verdict': verdict, 'merged': True, 'rows': rows}, replays)
        self.assertTrue(card['holdout'])
        self.assertTrue(card['headline'].startswith('保留日抽樣'))
        self.assertEqual(len(card['asks']), 1)
        self.assertIn('還原本週合併的流程修正', card['asks'][0]['options'])

    def test_infra_only(self):
        _, verdict = ws.holdout_rows({'results': [rep('2026/11/27', False, 1, infra=True)]}, False)
        self.assertIn('Google 服務暫時故障', verdict)

    def test_pass_card_has_no_question(self):
        replays = {'results': [rep('2026/11/27', True)]}
        rows, verdict = ws.holdout_rows(replays, True)
        card = notify.build_holdout_card('2026/12/04', {'verdict': verdict, 'merged': True, 'rows': rows}, replays)
        self.assertEqual(card['asks'], [])


if __name__ == '__main__':
    unittest.main()
