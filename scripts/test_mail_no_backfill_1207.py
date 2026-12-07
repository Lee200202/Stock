"""2026/12/07 管理者：補記的東西不要寫在郵件裡；同一天已有買賣的股票不再並列觀望。

事發：12/07 影片回顧「12/02 開盤聯發科賣在 4,300」，流程把這筆賣出記到 12/02（正確），
但 12/07 的信在 ② 裡多了一段「補記（記在其他日期，不列入當日買賣）• 2026/12/02 聯發科…」；
同時 12/02 原本那支影片的「觀望不碰 聯發科」還留著，12/02 網站同一天列了賣出又列觀望。

三處產生郵件文章：pipeline.render_record_chapter（固定格式）、pipeline.build_article（模型撰稿，
預設關閉）、GAS enforceArticleRecords_（每次刷新重建）。三處都不能再寫出別天的買賣。
跨來源的「買賣優先」放在 apply_sms_priority：每次寫入後都會對受影響日期跑一次。
"""
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault('SPREADSHEET_ID', 'test')
os.environ.setdefault('GEMINI_API_KEY', 'AIzaSyDUMMY_local_import_only_0000000000')
sys.path.insert(0, str(ROOT / 'pipeline'))
import pipeline as pl  # noqa: E402

TODAY, PAST = '2026/12/07', '2026/12/02'


def signals():
    return {
        'buy': [],
        'sell': [{'name': '聯發科', 'code': '2454', 'price': '4300', 'reason': '會員在12月2日開盤後以4300元全數賣出。',
                  '_date': PAST, '_seq': 1}],
        'holdings': [{'name': '宜鼎', 'code': '5289', 'note': '頭肩底右肩，續抱。', '_date': TODAY}],
        'watch_avoid': [{'name': '聯發科', 'code': '2454', 'price': '', 'reason': '彈到季線再賣，不急著買回。', '_date': TODAY}],
        'watch_watch': [],
        'market': [],
    }


class ArticleHasNoBackfill(unittest.TestCase):
    def test_fixed_article_drops_other_day_trades(self):
        s = signals()
        chapter = pl.render_record_chapter(s, TODAY)
        self.assertNotIn('補記', chapter)
        self.assertNotIn(PAST, chapter)
        self.assertNotIn('4300元全數賣出', chapter)
        self.assertIn('本支影片未說明當日具體買賣紀錄', chapter)
        self.assertIn('宜鼎', chapter)
        article = pl.canonical_article(s, TODAY)
        self.assertNotIn('補記', article)
        self.assertNotIn(PAST, article)

    def test_same_day_trade_still_listed(self):
        s = signals()
        s['sell'].append({'name': '台積電', 'code': '2330', 'price': '', 'reason': '今天開盤賣出。', '_date': TODAY})
        chapter = pl.render_record_chapter(s, TODAY)
        self.assertIn('| 台積電 | 2330 | 賣出 |', chapter)
        self.assertNotIn('聯發科 | 2454 | 賣出', chapter)

    def test_model_article_never_receives_backfill(self):
        self.assertNotIn('②-1補', pl.ARTICLE_SYSTEM)
        self.assertNotIn('補記前一交易日的買賣', pl.ARTICLE_SYSTEM)
        seen = {}

        def fake(system, payload, **kw):
            seen['payload'] = payload
            return '文章標題：x'
        with patch.dict(os.environ, {'GEMINI_ARTICLE_ENABLED': 'true'}), \
             patch.object(pl, 'call_gemini', side_effect=fake):
            article = pl.build_article('', signals(), TODAY)
        self.assertNotIn('4300元全數賣出', seen['payload'])
        self.assertNotIn('補記', seen['payload'])
        self.assertNotIn('補記', article)

    def test_gas_prompt_mirror_matches(self):
        text = (ROOT / 'public-site/gas-source/Adminpipeline.gs').read_text(encoding='utf-8-sig')
        start = text.index('var PIPE_ARTICLE_SYSTEM =')
        line = text[start:text.index('\n', start)]
        mirror = json.loads(line.split('=', 1)[1].strip().rstrip(';'))
        self.assertNotIn('②-1補', mirror)
        self.assertTrue(pl.ARTICLE_SYSTEM.startswith(mirror))

    def test_gas_rebuild_has_no_backfill(self):
        src = (ROOT / 'public-site/gas-source/Articlequality.gs').read_text(encoding='utf-8')
        self.assertNotIn('補記（', src)
        self.assertNotIn('_past', src)
        node = shutil.which('node')
        if not node:
            self.skipTest('沒有 node，只做靜態核對')
        audit = [{'影片日期': TODAY, '規則版本': 'context-json-v35', '來源影片ID': 'vid1207',
                  '判讀JSON': json.dumps(x, ensure_ascii=False)} for x in [
            {'batch': 'b1', 'category': 'manifest', 'item': {'status': 'published'}},
            {'batch': 'b1', 'category': 'sell', 'item': signals()['sell'][0]},
            {'batch': 'b1', 'category': 'market', 'item': {'kind': 'level', 'text': '加權指數守住37837。', '_evidence_verified': True}},
        ]]
        script = r'''
const fs = require('fs'), vm = require('vm');
const ctx = {Logger: {log() {}}, JSON, Math, String, Object, Array, RegExp, Number};
ctx.readSheetObjects_ = () => AUDIT;
ctx.fmtDate_ = v => String(v);
ctx.publicNarrative_ = t => String(t || '');
ctx.articleTitle_ = () => '標題';
ctx.recordChapter_ = () => '② 會員操作紀錄與持股明細\n\n②-1 當日明確說明之買入／賣出紀錄\n\n本支影片未說明當日具體買賣紀錄。\n\n②-2 影片中明講之「會員目前持有股票」\n\n宜鼎';
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), ctx);
const s = ctx.attachArticleEvidence_({}, '2026/12/07');
process.stdout.write(ctx.enforceArticleRecords_('', s, '2026/12/07'));
'''.replace('AUDIT', json.dumps(audit, ensure_ascii=False))
        out = subprocess.run([node, '-e', script, str(ROOT / 'public-site/gas-source/Articlequality.gs')],
                             capture_output=True, text=True, encoding='utf-8', timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn('加權指數守住37837', out.stdout)
        self.assertNotIn('補記', out.stdout)
        self.assertNotIn(PAST, out.stdout)
        self.assertNotIn('4300元全數賣出', out.stdout)


class Sheet:
    def __init__(self, rows):
        self.rows = rows

    def get_all_values(self):
        return [r[:] for r in self.rows]

    def delete_rows(self, number):
        self.rows.pop(number - 1)

    def batch_update(self, *a, **k):
        pass


class Book:
    def __init__(self, rows):
        self.ops = Sheet(rows)

    def worksheet(self, name):
        if name == '操作紀錄':
            return self.ops
        raise LookupError(name)


HEAD = ['日期', '股票名稱', '代號', '方向', '來源影片ID']


class TradeBeatsWatchAcrossVideos(unittest.TestCase):
    def test_backdated_trade_removes_that_days_watch(self):
        rows = [HEAD,
                [PAST, '聯發科', '2454', '觀望不碰', 'vid1202'],     # 12/02 自己影片的觀望
                [PAST, '智原', '3035', '觀望注意', 'vid1202'],       # 沒有買賣，不動
                [PAST, '聯發科', '2454', '賣出', 'vid1207'],         # 12/07 影片補記到 12/02 的賣出
                [TODAY, '聯發科', '2454', '觀望不碰', 'vid1207'],    # 12/07 當天的觀望，不同日期不動
                ['2026/12/03', '聯發科', '2454', '觀望注意', 'vid1203']]
        book = Book(rows)
        stat = pl.apply_sms_priority(book, [PAST, TODAY])
        self.assertEqual(stat['dropped'], 1)
        left = [(r[0], r[2], r[3]) for r in book.ops.rows[1:]]
        self.assertNotIn((PAST, '2454', '觀望不碰'), left)
        self.assertIn((PAST, '2454', '賣出'), left)
        self.assertIn((PAST, '3035', '觀望注意'), left)
        self.assertIn((TODAY, '2454', '觀望不碰'), left)
        self.assertIn(('2026/12/03', '2454', '觀望注意'), left)
        self.assertEqual(pl.apply_sms_priority(book, [PAST, TODAY])['dropped'], 0)

    def test_dates_outside_scope_untouched(self):
        rows = [HEAD, [PAST, '聯發科', '2454', '觀望不碰', 'vid1202'], [PAST, '聯發科', '2454', '賣出', 'vid1207']]
        book = Book(rows)
        self.assertEqual(pl.apply_sms_priority(book, [TODAY])['dropped'], 0)
        self.assertEqual(len(book.ops.rows), 3)

    def test_same_video_rows_left_to_its_own_run(self):
        # 同一支影片自己的買賣與觀望由 drop_traded_from_watch 在當輪處理；表上已存在的（例如人工改過）這裡不碰。
        rows = [HEAD, [PAST, '聯發科', '2454', '觀望不碰', 'vid1202'], [PAST, '聯發科', '2454', '賣出', 'vid1202']]
        book = Book(rows)
        self.assertEqual(pl.apply_sms_priority(book, [PAST])['dropped'], 0)

    def test_sms_and_manual_priority_unchanged(self):
        rows = [HEAD,
                [PAST, '聯發科', '2454', '觀望不碰', 'vid1202'],
                [PAST, '聯發科', '2454', '賣出', 'CMONEY-123'],
                [PAST, '宜鼎', '5289', '觀望注意', 'vid1202'],
                [PAST, '宜鼎', '5289', '觀望不碰', pl.MANUAL_ENTRY_PREFIX + '1']]
        book = Book(rows)
        self.assertEqual(pl.apply_sms_priority(book, [PAST])['dropped'], 2)
        left = [(r[2], r[3], r[4]) for r in book.ops.rows[1:]]
        self.assertEqual(left, [('2454', '賣出', 'CMONEY-123'), ('5289', '觀望不碰', pl.MANUAL_ENTRY_PREFIX + '1')])


if __name__ == '__main__':
    unittest.main()
