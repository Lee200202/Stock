"""2027/01/02：紀錄上持有的股票，說明沒過核對時改用部位固定句照常公開（12/11 管理者 Q4）——用真正的品質關卡驗，不用假關卡。

12/11 的測試把 quality_overview 換成假的，沒發現固定句沿用舊說明的核對紀錄、永遠過不了同一道關卡：
12/25、2027/01/01 兩次週檢討重播的 12/10 宜鼎、台積電、力積電與 12/31 譜瑞-KY 都因此沒有公開，修正沒有合併。
"""
import contextlib
import hashlib
import io
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline'))
os.environ.setdefault('SPREADSHEET_ID', 'offline')
os.environ.setdefault('GEMINI_API_KEY', 'offline')
with contextlib.redirect_stdout(io.StringIO()):
    import pipeline as p  # noqa: E402

RAW = '大家早安。我就說你們就去買跌的，跌的台積電，跌的台達電，跌的宜鼎。好，我們等一下再講。'
NOTE = '宜鼎在記憶體族群中屬於逢低可關注標的。'


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


class HeldFallbackTest(unittest.TestCase):
    def quarantine(self, extra, opened=True, category='holdings'):
        row = dict({'name': '宜鼎', 'code': '5289', 'note': NOTE, 'reason': NOTE, '_date': '2026/12/10',
                    'evidence': ['跌的宜鼎']}, **extra)
        signals = {category: [row], '_verdicts': {'5289': {'open': opened}}}
        with patch.object(p, '_CODE_MAP', {'5289': '宜鼎', '2330': '台積電', '2308': '台達電'}), \
                contextlib.redirect_stdout(io.StringIO()):
            p.quarantine_public_rows(signals, RAW)
            hard = p.quality_overview({c: signals.get(c, []) for c in p.SIGNAL_CATEGORIES}, RAW, check_chapters=False)[1]
        return signals, hard

    BLOCKERS = {
        '逐項審閱未完成': {'_source_fact_ledger': {'claims': []}},
        '子句投影待核': {'_source_projection_pending': True, '_source_fact_ledger': {'claims': []}},
        '主體尚未核實': {'_source_fact_ledger': {'claims': []}, '_source_attribution_review': {
            'status': 'insufficient', 'source_facts_required': True, 'text_sha256': sha(NOTE), 'source_sha256': sha(RAW),
            'notice_sha256': p.attribution_notice_sha(RAW), 'claims': [], 'explanation': '待核'}},
    }

    def test_real_gate_accepts_fixed_sentence(self):
        for why, extra in self.BLOCKERS.items():
            with self.subTest(why=why):
                signals, hard = self.quarantine(extra)
                self.assertEqual([r['note'] for r in signals['holdings']], ['宜鼎為紀錄上仍持有的會員持股，今天有點名本股，部位不變。'])
                self.assertFalse(signals['_publication_quarantine'])
                self.assertEqual(hard, [])

    def test_not_on_record_or_watch_stays_quarantined(self):
        for why, extra in self.BLOCKERS.items():
            with self.subTest(why=why):
                self.assertEqual(self.quarantine(extra, opened=False)[0]['holdings'], [])
                self.assertEqual(self.quarantine(extra, category='watch_watch')[0]['watch_watch'], [])

    def test_clean_row_keeps_its_own_note(self):
        signals, _ = self.quarantine({})
        self.assertEqual(signals['holdings'][0]['note'], NOTE)


if __name__ == '__main__':
    unittest.main()
