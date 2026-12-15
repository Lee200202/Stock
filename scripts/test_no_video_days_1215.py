"""2026/12/15 管理者：同影片空白等待列、多天請假預告、營收認股（不連網、不呼叫模型）。"""
import hashlib
import importlib.util
import json
import os
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault('SPREADSHEET_ID', 'test')
os.environ.setdefault('GEMINI_API_KEY', 'AIzaSyDUMMY_local_import_only_0000000000')
sys.path[:0] = [str(ROOT), str(ROOT / 'scripts' / 'daily_review')]
import transcript as tx  # noqa: E402  先以套件方式載入 pipeline.*
from pipeline import show_leave as sl, video_rows as vr  # noqa: E402
import fetch_day  # noqa: E402
_spec = importlib.util.spec_from_file_location('pipeline_main_1215', ROOT / 'pipeline' / 'pipeline.py')
pl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pl)

D = '2026/12/15'
HEAD = ['影片ID', '發布日期', '標題', '處理狀態', '失敗原因', '原始逐字稿內容', '修飾後逐字稿內容', '原文更新時間', '來源別名', '逐字稿來源']


def row(vid, status, raw='', src='', alias='', day=D, polished=''):
    return dict(zip(HEAD, [vid, day, 't', status, '', raw, polished, '2026/12/15 11:21:00' if raw else '', alias, src]))


FULL = '字' * 300


class Sheet:
    def __init__(self, rows): self.rows = [dict(r) for r in rows]
    def get_all_records(self): return [dict(r) for r in self.rows]
    def row_values(self, i): return HEAD if i == 1 else [self.rows[i - 2][h] for h in HEAD]
    def delete_rows(self, i): del self.rows[i - 2]


class BlankRows(unittest.TestCase):
    def test_1215_blank_waiting_row_removed_and_full_row_kept(self):
        for rows in ([row('A', '等待中'), row('A', '完成', FULL, '自動')], [row('A', '完成', FULL, '自動'), row('A', '等待中')]):
            ws = Sheet(rows)
            self.assertEqual(vr.drop_blank_duplicates(ws, D), 1)
            self.assertEqual([r['處理狀態'] for r in ws.rows], ['完成'])

    def test_never_removes_rows_that_matter(self):
        keep = [[row('A', '等待中')],                                                     # 還沒有原稿
                [row('A', '完成', FULL), row('B', '等待中')],                                # 同一天另一支影片
                [row('A', '完成', FULL), row('A', '等待中', src='手動保留')],
                [row('A', '完成', FULL), row('MANUAL-20261215', '等待中')],
                [row('A', '完成', FULL), row('A', '等待中', polished='有字')],
                [row('A', '完成', FULL), row('A', '等待中', day='2026/12/14')],
                [row('A', '完成', '太短'), row('A', '等待中')]]
        for rows in keep:
            ws = Sheet(rows)
            self.assertEqual(vr.drop_blank_duplicates(ws, D), 0, rows)
            self.assertEqual(len(ws.rows), len(rows))

    def test_alias_and_earlier_days_and_several_blanks(self):
        ws = Sheet([row('B', '等待中'), row('A', '失敗', day='2026/12/11'), row('A', '完成', FULL, alias='A,B'), row('NO_VIDEO_x', '今日無影片'),
                    row('A', '完成', FULL, day='2026/12/11')])
        self.assertEqual(vr.drop_blank_duplicates(ws, vr.recent_days(D)), 3)
        self.assertEqual([r['發布日期'] for r in ws.rows], [D, '2026/12/11'])

    def test_row_changed_meanwhile_is_kept_and_errors_never_raise(self):
        ws = Sheet([row('A', '等待中'), row('A', '完成', FULL)])
        first = ws.get_all_records
        def late():
            out = first(); ws.rows[0]['原始逐字稿內容'] = '剛貼上'; return out
        ws.get_all_records = late
        self.assertEqual(vr.drop_blank_duplicates(ws, D), 0)
        ws.get_all_records = lambda: 1 / 0
        self.assertEqual(vr.drop_blank_duplicates(ws, D), 0)

    def test_readers_pick_the_full_row(self):
        rows = [row('A', '等待中'), row('A', '完成', FULL, '自動')]
        self.assertEqual(pl.select_transcript_row(rows, '', D)[1]['處理狀態'], '完成')
        src = (ROOT / 'scripts/daily_review/fetch_day.py').read_text(encoding='utf-8')
        self.assertIn("pl.select_transcript_row(rows_of(book.worksheet('影片清單'))[1], '', day)", src)
        self.assertNotIn("videos[0] if videos", src)


TALK = '我在這邊要跟你們請假，請假三天，我有私人的事情，啊，請假，禮拜三、禮拜四、禮拜五我要請假三天。我們下一次會見面的時間，是下禮拜一。'


class Leave(unittest.TestCase):
    def test_1215_three_days(self):
        f = sl.announced('大家早。' + TALK, date(2026, 12, 15))
        self.assertEqual(f['dates'], [date(2026, 12, 16), date(2026, 12, 17), date(2026, 12, 18)])
        self.assertEqual(f['resume'], date(2026, 12, 21))
        why = sl.reason(date(2026, 12, 17), date(2026, 12, 15), f)
        self.assertIn('12/17（四） 沒有影片：12/15（二） 的節目預告請假', why)
        self.assertIn('預計 12/21（一） 恢復', why)

    def test_other_wordings(self):
        for text, want in (('讓我明天休息一天。', [date(2026, 12, 16)]), ('我明天請假。', [date(2026, 12, 16)]),
                           ('我要請假兩天，明天開始。', [date(2026, 12, 16), date(2026, 12, 17)]),
                           ('下禮拜一、禮拜二我要請假。', [date(2026, 12, 21), date(2026, 12, 22)])):
            f = sl.announced(text, date(2026, 12, 15))
            self.assertEqual(f and f['dates'], want, text)

    def test_replayed_false_alarms_stay_out(self):
        for text, d in (('我也要好好休息一下，非常謝謝你們，我們下禮拜一同一時間我們再見。', date(2026, 9, 18)),
                        ('我明天不要了，我明天放假前一天，我不想要再講什麼優惠活動。', date(2026, 10, 7)),
                        ('記者禮拜四快收盤，發這個新聞，我們放假放三天，放完三天，禮拜一開盤直接殺跌停。', date(2026, 10, 13)),
                        ('所以下禮拜一我會先告訴會員，讓我好休息禮拜一會跟你們講。', date(2026, 8, 28)),
                        ('明天放假的機率好像很低。', date(2026, 7, 9)), ('我明天請假嗎？', date(2026, 12, 15)),
                        ('如果我明天請假，你們怎麼辦。', date(2026, 12, 15)), ('你們明天要跟公司請假。', date(2026, 12, 15)),
                        ('我們明天同一時間再見。', date(2026, 10, 21))):
            self.assertIsNone(sl.announced(text, d), text)

    def notice(self, rows, target):
        with patch.object(tx, 'video_sheet', return_value=(Sheet(rows), HEAD)), patch.object(tx, 'sheets_retry', side_effect=lambda f, *a, **k: f(*a, **k)):
            return tx.prior_show_notice(object(), target)

    def test_all_three_days_look_back_to_the_announcement(self):
        rows = [row('A', '完成', TALK + FULL, '自動')]
        for d in (16, 17, 18):
            self.assertIn('12/15（二） 的節目預告請假', self.notice(rows, date(2026, 12, d)))
        self.assertEqual(self.notice(rows, date(2026, 12, 21)), '')

    def test_newer_show_overrides_the_announcement(self):
        rows = [row('A', '完成', TALK + FULL, '自動'), row('B', '完成', FULL, '自動', day='2026/12/16')]
        self.assertEqual(self.notice(rows, date(2026, 12, 17)), '')
        self.assertEqual(self.notice([], date(2026, 12, 16)), '')

    def test_review_reason_and_workflow_gate(self):
        why = sl.reason(date(2026, 12, 16), date(2026, 12, 15), sl.announced(TALK, date(2026, 12, 15)))
        rows = [{'時間': '2026/12/16 11:10:00', '類別': '預告停播', '說明': why + '。11:10 已查當日頻道無影片，停止密集輪詢，12:00 再確認。'}]
        self.assertEqual(fetch_day.no_video_reason(rows, '2026/12/16'), why)
        self.assertEqual(fetch_day.no_video_reason(rows, '2026/12/17'), '')
        wf = (ROOT / '.github/workflows/transcript.yml').read_text(encoding='utf-8')
        self.assertLess(wf.index('id: leave'), wf.index('dispatch-screen-early'))
        self.assertIn("steps.leave.outputs.planned != 'true' && ", wf)


TABLE = {'5536': ('聖暉*', 70.8, 134.1, '11511'), '1111': ('甲', 20.0, 30.0, '11511'), '2222': ('乙', 21.5, 31.0, '11511')}
SHENG = ('國巨328以下不要賣。大環境那麼爛，你看這支股票我們前面是不是賺過？你看1490，跌到500多。你看，月成長70%，年成長134%。'
         '好到爆，我也不敢買啊。現在大環境我怎麼買？來，我給你們看銅箔基板，為什麼我叫你們不要買？')


def bars():
    """近一年日K：先在 1400 上下、7/3 高點 1490，之後跌到 564，12/11 收 687、12/14 盤中 620。"""
    from datetime import date, timedelta
    out, day = {}, date(2026, 5, 1)
    while day <= date(2026, 12, 15):
        if day.weekday() < 5:
            px = 1400 if day < date(2026, 8, 1) else 640
            out[day.strftime('%Y/%m/%d')] = (px, px + 5, px - 5, px)
        day += timedelta(days=1)
    out['2026/07/03'] = (1410, 1490, 1405, 1430); out['2026/11/23'] = (600, 610, 564, 600)
    out['2026/12/11'] = (700, 718, 679, 687); out['2026/12/14'] = (700, 711, 620, 625)
    out['2026/12/16'] = (9000, 9999, 9000, 9999)      # 節目之後的行情不能拿來對
    return out


FACTS = pl.price_facts(bars(), '2026/12/15')
CHECKS = [{'said': '1490', 'actual': '2026/07/03 最高 1490', 'ok': True}, {'said': '500多', 'actual': '2026/11/23 最低 564', 'ok': True}]


class PriceCheck(unittest.TestCase):
    Q = ['你看1490，跌到500多。', '4325444，你有沒有看到？', '11月變八字頭。', '月成長70%，年成長134%。', '昨天還殺跌停欸。']

    def test_facts_use_only_the_past_year_up_to_the_show(self):
        self.assertEqual(FACTS['year_high'], {'price': 1490, 'date': '2026/07/03'})
        self.assertEqual(FACTS['low_after_high'], {'price': 564, 'date': '2026/11/23'})
        last = [d for d in FACTS['recent_days'] if d['date'] == '2026/12/14'][0]
        self.assertEqual((last['chg_pct'], last['low_pct']), (-9.0, -9.8))
        self.assertIsNone(pl.price_facts({}, '2026/12/15'))
        self.assertIsNone(pl.price_facts(bars(), '2027/02/01'))      # 太久沒有行情

    def test_all_prices_must_be_checked_and_match(self):
        self.assertEqual(pl.price_check_problem(self.Q, FACTS, CHECKS), '')
        self.assertIn('500', pl.price_check_problem(self.Q, FACTS, CHECKS[:1]))                                   # 漏核對
        self.assertIn('不符', pl.price_check_problem(self.Q, FACTS, [CHECKS[0], dict(CHECKS[1], ok=False)]))      # AI 說不符
        self.assertIn('沒有回', pl.price_check_problem(self.Q, FACTS, None))
        self.assertIn('日K', pl.price_check_problem(self.Q, None, CHECKS))                                        # 沒有行情可對
        self.assertIn('不符', pl.price_check_problem(self.Q, FACTS, CHECKS + [{'said': '跌停', 'actual': '漲 2%', 'ok': False}]))

    def test_program_overrules_a_wrong_ai_match(self):
        cheap = {'year_high': {'price': 88, 'date': 'x'}, 'low_after_high': {'price': 30, 'date': 'x'}, 'year_low': {'price': 30, 'date': 'x'}, 'recent_days': []}
        self.assertIn('不在近一年', pl.price_check_problem(self.Q, cheap, CHECKS))
        self.assertIn('不在原話', pl.price_check_problem(self.Q, FACTS, CHECKS + [{'said': '700', 'actual': '', 'ok': True}]))

    def test_no_price_said_needs_no_market_data(self):
        self.assertEqual(pl.price_check_problem(['月成長70%，年成長134%。', '我不敢買。'], None, []), '')


class IdentifiedSubject(unittest.TestCase):
    """主體對照把沒唸股名的話歸給前面那一檔：只有有身分證明的那一列、而且事實出自那一段，才改認本股。"""
    RAW = '國巨328以下不要賣，月線還在。你看這支股票1490，跌到500多。月成長70%，年成長134%。好到爆，現在大環境我怎麼買？華通跌破季線不要碰。'
    Q = ['你看這支股票1490，跌到500多。', '月成長70%，年成長134%。', '好到爆，現在大環境我怎麼買？']
    SHA = hashlib.sha256(RAW.encode()).hexdigest()

    def review(self, text, statement, passage=True, quotes=None):
        ledger = pl._validate_source_facts({'facts': [dict(id='F1', subject_codes=['2327'], source_ids=['S0001'], statement=statement)]}, self.RAW, {'2327', '5536'})
        row = dict(code='5536', name='聖暉', reason=text, _source_fact_ledger=ledger, _source_claim_bindings={'source_sha256': self.SHA, 'claims': {
            'c0': {'text_sha256': hashlib.sha256(pl._note_claims(text)[0]['text'].encode()).hexdigest(), 'relation': 'entailed', 'coverage': 'partial', 'fact_ids': ['F1'], 'subject_checks': {}}}})
        if passage:
            row['_identified_passage'] = {'code': '5536', 'quotes': quotes or self.Q, 'source_sha256': self.SHA}
        item = {'source_review': {'claims': [dict(id='c0', status='supported', subject='聖暉', subject_code='5536', source_ids=['S0001'], source_fact_ids=['F1'], explanation='原句支持')]}}
        return pl._validated_source_review(item, row, text, self.RAW), ledger

    def test_identified_passage_belongs_to_the_stock(self):
        r, ledger = self.review('聖暉營收月增70%、年增134%。', '月成長70%、年成長134%')
        self.assertEqual(r['status'], 'supported', r['explanation'])
        self.assertIn('月成長70%，年成長134%', r['claims'][0]['source_quote'])      # 原稿原字，數字不黏在一起
        self.assertNotIn('國巨', r['claims'][0]['source_quote'])
        self.assertEqual(ledger['facts']['F1']['subject_codes'], ['2327'])           # 帳本不改

    def test_separate_quotes_of_a_price_matched_stock_are_located_one_by_one(self):
        # 靠收盤價認出的那一檔，引文是一句一句的，不連續；每句在原稿唯一才拿來定位
        q = ['你看這支股票1490，跌到500多。', '好到爆，現在大環境我怎麼買？']
        self.assertEqual(self.review('聖暉從1490元跌到500多元。', '這支股票1490，跌到500多', quotes=q)[0]['status'], 'supported')
        self.assertEqual(self.review('聖暉營收月增70%、年增134%。', '月成長70%、年成長134%', quotes=q)[0]['status'], 'insufficient')   # 沒有引到的那一句不算

    def test_without_proof_or_outside_the_passage_stays_blocked(self):
        self.assertEqual(self.review('聖暉營收月增70%、年增134%。', '月成長70%、年成長134%', passage=False)[0]['status'], 'insufficient')
        self.assertEqual(self.review('聖暉328以下不要賣。', '國巨328以下不要賣，月線還在')[0]['status'], 'insufficient')   # 隔壁那檔的話
        self.assertEqual(self.review('聖暉營收月增70%、年增328%。', '月成長70%、年成長134%')[0]['status'], 'insufficient')  # 數字不在段內
        self.assertEqual(self.review('聖暉營收月增70%、年增134%。', '月成長70%、年成長134%', quotes=['原稿沒有這一段。'])[0]['status'], 'insufficient')


class ConclusionGate(unittest.TestCase):
    TEXT = '聖暉雖然營收月增與年增表現極佳，但因大環境不佳且先前曾出現跌停，目前並未建議買進。其股價先前曾從1,490元跌到500多，並跌回前面的起漲點。'

    def kept(self, text, **extra):
        s = {'watch_watch': [dict({'code': '5536', 'name': '聖暉*', 'reason': text}, **extra)]}
        return len(pl.gate_watch_conclusions(s)['watch_watch'])

    def test_not_recommending_to_buy_is_a_conclusion(self):
        self.assertEqual(self.kept(self.TEXT), 1)
        self.assertEqual(self.kept('聖暉營收月增70%，昨天跌停。'), 0)                                              # 只有行情照舊不公開
        self.assertEqual(self.kept('聖暉營收月增70%，昨天跌停。', _identified_passage={'code': '5536'}), 1)        # 二次稽核已裁決
        self.assertEqual(self.kept('', _identified_passage={'code': '5536'}), 0)                                   # 空白說明仍不公開


class NoteWording(unittest.TestCase):
    def test_unfinished_concession_is_completed_without_changing_facts(self):
        f = pl.finish_concessions
        self.assertEqual(f('聖暉跌回並跌破前面的起漲點，雖然基本面好到爆。'), '聖暉跌回並跌破前面的起漲點，但基本面好到爆。')
        self.assertEqual(f('聖暉大跌。雖然業績好到爆。'), '聖暉大跌。業績好到爆。')
        self.assertEqual(f('但大環境差，雖然業績好到爆。'), '但大環境差，業績好到爆。')
        for whole in ('雖然業績好，但大環境差。', '雖然業績好。但大環境差，先不買。', '雖說業績好，仍要等。',
                      '跌破前波起漲點，雖遭錯殺但大環境條件未到仍須審慎觀望。', '有買盤進駐，雖未持有但提醒328以下切勿殺低。', '跌深，雖然業績好也不宜追。', '業績好，大環境差。', ''):
            self.assertEqual(f(whole), whole)
        s = {'watch_watch': [{'reason': '甲跌破起漲點，雖然業績好到爆。'}, {'reason': '乙跌，雖然業績好到爆。', '_manual_note_kept': True}]}
        pl.finish_public_concessions(s)
        self.assertEqual([r['reason'] for r in s['watch_watch']], ['甲跌破起漲點，但業績好到爆。', '乙跌，雖然業績好到爆。'])

    def test_generic_company_profit_is_not_the_stocks_own(self):
        g, n = pl._generic_profit_only, ['台勝科']
        talk = ['台勝科，這個都是他們過去買很多的股票。我問你啦，一家公司賺那麼多錢，EPS那麼高，股票被投信殺的亂七八糟。']
        self.assertTrue(g('儘管公司賺錢且EPS很高，仍受投信殺盤影響。', talk, n))
        w = pl._without_generic_profit
        self.assertEqual(w('台勝科是投信過去買很多、現在隨便亂砍的股票，投資人面對一家公司賺很多錢，EPS又高。', talk, n), '台勝科是投信過去買很多、現在隨便亂砍的股票。')
        self.assertEqual(w('台勝科今年EPS 20元。', ['台勝科今年EPS 20元。'], n), '台勝科今年EPS 20元。')      # 本股自己的獲利不動
        self.assertFalse(g('台勝科過去遭投信大量買進。', talk, n))                                    # 沒寫獲利
        self.assertFalse(g('公司賺錢。', ['台勝科是一家公司賺很多錢的。'], n))                         # 那一句點了本股
        self.assertFalse(g('公司獲利佳，EPS很高。', ['它今年EPS 20塊，公司很賺錢。'], n))              # 不是泛稱
        self.assertFalse(g('公司獲利佳。', ['一家公司賺那麼多錢。', '它去年賺了一個股本。'], n))       # 有一句在講本股


class Revenue(unittest.TestCase):
    def test_official_revenue_is_retried_when_the_site_drops_the_connection(self):
        row = {'公司代號': '5536', '公司名稱': '聖暉*', '營業收入-上月比較增減(%)': '70.8', '營業收入-去年同月增減(%)': '134.1', '資料年月': '11511'}
        ok = type('R', (), {'json': lambda self: [row] * 600})()
        drop = pl.requests.ConnectionError('reset')
        with patch.object(pl.requests, 'get', side_effect=[drop, ok, drop, drop, ok]), patch.object(pl.time, 'sleep') as s:
            self.assertEqual(pl.monthly_revenue()['5536'][1], 70.8)
        self.assertEqual(s.call_count, 3)
        with patch.object(pl.requests, 'get', side_effect=drop), patch.object(pl.time, 'sleep'):
            self.assertRaises(pl.requests.ConnectionError, pl.monthly_revenue)

    def test_unique_match_only(self):
        self.assertEqual(pl.match_revenue(70, 134, TABLE)[0], '5536')
        self.assertEqual(pl.match_revenue(20, 30, TABLE)[0], '')       # 附近還有第二檔
        self.assertEqual(pl.match_revenue(50, 50, TABLE)[0], '')

    def test_passage_stops_at_other_stocks(self):
        p = pl.revenue_passages(SHENG, {'國巨'})
        self.assertEqual(len(p), 1)
        joined = ''.join(p[0]['quotes'])
        self.assertIn('跌到500多', joined); self.assertIn('我也不敢買', joined)
        self.assertNotIn('國巨', joined); self.assertNotIn('銅箔基板', joined)
        self.assertEqual(pl.revenue_passages('聖暉月成長70%，年成長134%。', {'聖暉'}), [])

    def run_flow(self, audit, signals=None, table=TABLE):
        with patch.object(pl, 'monthly_revenue', return_value=table), patch.object(pl, 'get_code_map', return_value={'5536': '聖暉*'}), \
             patch.object(pl, 'held_codes', return_value=set()), patch.object(pl, 'budget_left', return_value=999), \
             patch.object(pl, 'GEMINI_KEYS', ['k']), patch.object(pl, '_daily_ohlc', return_value={}), \
             patch.object(pl, '_yahoo_ohlc', return_value=bars()), patch.object(pl, 'public_narrative', side_effect=lambda t, r, s: t), \
             patch.object(pl, 'log_revenue_match') as logged, patch.object(pl, 'audit_unnamed_matches', side_effect=audit) as a:
            out = pl.identify_by_revenue(object(), signals or {'watch_avoid': [{'name': '國巨', 'code': '2327'}]}, SHENG, D)
        return out, a, logged

    def test_listed_after_audit_and_admin_row_written(self):
        out, _, logged = self.run_flow(lambda e, d: {'r0': ('watch_watch', '說明', ['q'])})
        self.assertEqual([(r['code'], r['reason']) for r in out['watch_watch']], [('5536', '說明')])
        self.assertEqual(out['watch_watch'][0]['_identified_passage']['code'], '5536')
        logged.assert_called_once()
        self.assertEqual(_.call_args[0][0][0]['market']['price_facts']['year_high']['price'], 1490)     # 實際股價有交給 AI

    def test_not_listed_when_audit_rejects_or_already_listed_or_data_missing(self):
        out, _, logged = self.run_flow(lambda e, d: {})
        self.assertNotIn('watch_watch', out); logged.assert_not_called()
        _, a, _ = self.run_flow(lambda e, d: {}, {'watch_watch': [{'name': '別名', 'code': '5536'}]}); a.assert_not_called()
        _, a, _ = self.run_flow(lambda e, d: {}, table={}); a.assert_not_called()

    def audit(self, sentences, market, checks=CHECKS):
        entry = {'id': 'r0', 'candidate': '聖暉', 'code': '5536', 'held': False, 'market': market, 'clues': [], 'summary': '',
                 'quotes': ['你看1490，跌到500多。', '你看，月成長70%，年成長134%。', '好到爆，我也不敢買啊。', '現在大環境我怎麼買？']}
        reply = {'audits': [{'id': 'r0', 'accept': True, 'category': 'watch_watch', 'sentences': sentences, 'price_checks': checks, 'why': ''}]}
        with patch.object(pl, 'call_gemini', return_value=json.dumps(reply, ensure_ascii=False)):
            return pl.audit_unnamed_matches([entry], D)

    def test_revenue_note_checks_numbers_against_the_whole_passage(self):
        s = [{'text': '聖暉營收月增70%、年增134%，股價從1,490元跌到500多元，只因大環境還沒到才不買。', 'source_ids': ['s1']}]
        out = self.audit(s, {'identified_by': '官方營收', 'price_facts': FACTS})
        self.assertEqual(out['r0'][0], 'watch_watch')
        self.assertIn('134%', out['r0'][1])
        self.assertEqual(self.audit(s, {'prev_close': 500}), {})           # 行情比對那條路照舊嚴格
        bad = [{'text': '聖暉目標價900元，營收月增70%。', 'source_ids': ['s1']}]
        self.assertEqual(self.audit(bad, {'identified_by': '官方營收', 'price_facts': FACTS}), {})   # 原話沒有的數字仍不收

        self.assertEqual(self.audit(s, {'identified_by': '官方營收', 'price_facts': FACTS}, None), {})   # AI 沒核對股價就不收

    def test_excluded_common_word_does_not_cut_the_passage(self):
        talk = SHENG.replace('好到爆，', '這幾乎是全國最高。好到爆，')
        with patch.object(pl, 'monthly_revenue', return_value=TABLE), patch.object(pl, 'get_code_map', return_value={'5536': '聖暉*'}), \
             patch.object(pl, 'held_codes', return_value=set()), patch.object(pl, 'budget_left', return_value=999), patch.object(pl, 'GEMINI_KEYS', ['k']), \
             patch.object(pl, '_daily_ohlc', return_value={}), patch.object(pl, '_yahoo_ohlc', return_value=bars()), \
             patch.object(pl, 'audit_unnamed_matches', return_value={}) as a:
            pl.identify_by_revenue(object(), {'ignored': [{'name': '全國', 'code': '9937'}], 'watch_avoid': [{'name': '國巨', 'code': '2327'}]}, talk, D)
        self.assertIn('我也不敢買', ''.join(a.call_args[0][0][0]['quotes']))

    def test_ordinary_day_makes_no_request(self):
        with patch.object(pl, 'monthly_revenue') as m:
            pl.identify_by_revenue(object(), {}, '今天大盤震盪。', D)
        m.assert_not_called()


if __name__ == '__main__':
    unittest.main()
