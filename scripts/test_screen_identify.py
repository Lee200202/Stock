"""直播畫面辨識的純函式與模型包裝（不連 Gemini、不連試算表）。

2026/11/12 晚改版：採用外部 AI 建議（結構化輸出、證據守門、詞庫撤銷、用量紀錄），
大部分案例取自其交付的 test_proposal.py；另加本 repo 的調整（代號對上時允許簡稱／KY 寫法差異、
保留十天歸納的說法清單、新股名在嚴格條件下自動採用）。
"""
import json
import os
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE), str(HERE / 'daily_review')]
os.environ.setdefault('GEMINI_API_KEY', 'offline')

import screen_contracts as s  # noqa: E402
import vocab_learn as v  # noqa: E402
from common import LOG_TABS  # noqa: E402
from screen_refs import day_rows, parse_batch  # noqa: E402


def observation(**extra):
    row = dict(second=20, visual_second=20, said='看這一檔的量價', heard='這一檔',
               screen_code='1111', screen_name='甲公司', confidence='清楚', scene='chart',
               target_match='same', speech_kind='deictic', note='左上標題')
    row.update(extra)
    return row


def parse(row, start=0, end=900):
    return s.parse_items(json.dumps(dict(time_origin='video', coverage='complete', items=[row]), ensure_ascii=False), start, end)


class Contract(unittest.TestCase):
    def test_valid(self):
        got = parse(observation())[0]
        self.assertEqual((got['sec'], got['time'], got['code'], got['name']), (20, '0:00:20', '1111', '甲公司'))

    def test_time_is_never_guessed(self):
        # 片段 [900,1800) 回 20 秒：不猜成片段內時間，這一筆丟掉並計數，其他筆照收
        text = json.dumps(dict(time_origin='video', coverage='complete',
                               items=[observation(), observation(second=930, visual_second=930)]), ensure_ascii=False)
        got, dropped = s.parse_report(text, 900, 1800)
        self.assertEqual(([g['sec'] for g in got], dropped), ([930], {'時間不在本段': 1}))

    def test_bare_list_and_fence(self):
        got = s.parse_items('```json\n' + json.dumps([observation()], ensure_ascii=False) + '\n```', 0, 900)
        self.assertEqual(got[0]['sec'], 20)

    def test_bad_json_is_failure(self):
        self.assertIsNone(s.parse_items('not json', 0, 900))

    def test_empty_is_success(self):
        self.assertEqual(s.parse_items('{"time_origin":"video","coverage":"complete","items":[]}', 0, 900), [])

    def test_partial_is_failure(self):
        self.assertIsNone(s.parse_items('{"coverage":"partial","time_origin":"video","items":[]}', 0, 900))

    def test_end_exclusive(self):
        self.assertEqual(parse(observation(second=900)), [])

    def test_bool_is_not_second(self):
        self.assertEqual(parse(observation(second=True)), [])

    def test_old_style_time_string(self):
        row = observation()
        del row['second']
        row['time'] = '0:00:20'
        self.assertEqual(parse(row)[0]['sec'], 20)
        row['time'] = '2:10'                       # 片段 [900,1800) 內的「2:10」不猜成 0:17:10
        self.assertEqual(s.parse_report(json.dumps([row]), 900, 1800), ([], {'時間不在本段': 1}))

    def test_missing_labels_cannot_be_clear(self):
        row = observation()
        del row['scene'], row['target_match']
        got = s.check_codes(parse(row), {'1111': '甲公司'})[0]
        self.assertEqual((got['scene'], got['target_match'], got['confidence']), ('other', 'uncertain', '模糊'))

    def test_unknown_confidence_dropped(self):
        self.assertEqual(s.parse_report(json.dumps([observation(confidence='怪')]), 0, 900), ([], {'把握不明': 1}))

    def test_no_digit_stripping(self):
        got = parse(observation(screen_code='5289-KY'))[0]
        self.assertEqual((got['code'], got['raw_code']), ('', '5289-KY'))

    def test_conflict_keeps_both_observations(self):
        got = s.check_codes(parse(observation(screen_name='乙公司')), {'1111': '甲公司', '2222': '乙公司'})[0]
        self.assertEqual((got['code'], got['name'], got['confidence']), ('1111', '乙公司', '模糊'))

    def test_empty_registry_cannot_certify(self):
        self.assertEqual(s.check_codes(parse(observation()), {})[0]['confidence'], '模糊')

    def test_chat_is_not_same_subject(self):
        self.assertEqual(s.check_codes(parse(observation(scene='chat')), {'1111': '甲公司'})[0]['confidence'], '模糊')

    def test_code_only_is_not_certified(self):
        self.assertEqual(s.check_codes(parse(observation(screen_name='')), {'1111': '甲公司'})[0]['confidence'], '模糊')

    def test_no_prefix_matching_across_stocks(self):
        self.assertFalse(s.same_stock('甲公司', '甲'))
        self.assertFalse(s.same_stock('甲公司-KY', '甲公司'))

    def test_spelling_variant_under_same_code(self):
        # 代號已對上時，簡稱與全名、KY 有無都算同一檔（這是寫法差異，不是兩家公司）
        codes = {'1111': '甲公司-KY', '2222': '乙丙'}
        self.assertEqual(s.check_codes(parse(observation(screen_name='甲公司')), codes)[0]['confidence'], '清楚')
        self.assertEqual(s.check_codes(parse(observation(screen_code='2222', screen_name='乙丙先進')), codes)[0]['confidence'], '清楚')
        self.assertFalse(s.name_variant('乙', '乙丙'))  # 單字前綴不算

    def test_correction_sentence_kept(self):
        row = s.check_codes(parse(observation(said='不是乙公司，叫做甲公司', heard='甲公司', speech_kind='explicit')), {'1111': '甲公司'})[0]
        self.assertFalse(s.explicit(row))
        row = s.check_codes(parse(observation(said='這一檔是不是乙公司？不是，是甲公司', heard='甲公司', speech_kind='explicit')), {'1111': '甲公司'})[0]
        self.assertFalse(s.explicit(row))

    def test_direct_explicit_removed(self):
        row = s.check_codes(parse(observation(said='甲公司看起來不錯', heard='甲公司', speech_kind='explicit')), {'1111': '甲公司'})[0]
        self.assertTrue(s.explicit(row))

    def test_heard_holding_whole_sentence(self):
        # 2026/11/12 實跑：模型把整句填進 heard，仍要認出有說出名稱
        said = '甲公司是不是底部有爆大量'
        row = s.check_codes(parse(observation(said=said, heard=said, speech_kind='explicit')), {'1111': '甲公司'})[0]
        self.assertTrue(s.explicit(row))

    def test_explicit_with_ky_spelling(self):
        row = s.check_codes(parse(observation(said='甲公司底部有人吃貨', heard='甲公司', speech_kind='explicit')), {'1111': '甲公司-KY'})[0]
        self.assertTrue(s.explicit(row))

    def test_not_listed(self):
        codes = {'1111': '甲公司'}
        rows = parse(observation(screen_code='', screen_name='Micron', speech_kind='explicit'))
        self.assertTrue(s.not_listed(rows[0], codes))
        rows = parse(observation(screen_code='', screen_name='黃金', heard='黃金', speech_kind='explicit'))
        self.assertTrue(s.not_listed(rows[0], codes))
        rows = parse(observation(screen_code='', screen_name='', confidence='沒有顯示', speech_kind='explicit'))
        self.assertTrue(s.not_listed(rows[0], codes))
        # 指代或聽錯、畫面沒東西：留著給複核（例：只有講者時說「這一檔」）
        rows = parse(observation(screen_code='', screen_name='', confidence='沒有顯示', speech_kind='misheard'))
        self.assertFalse(s.not_listed(rows[0], codes))
        # 有代號、或名稱在代號表：留著
        self.assertFalse(s.not_listed(parse(observation(speech_kind='explicit'))[0], codes))
        self.assertFalse(s.not_listed(parse(observation(screen_code='', speech_kind='explicit'))[0], codes))
        self.assertFalse(s.not_listed(parse(observation(screen_code='', screen_name='黃金', speech_kind='explicit'))[0], {}))
        # 畫面名稱其實是聽到的錯名（音像某一檔上市櫃股名）：留著
        self.assertFalse(s.not_listed(parse(observation(screen_code='', screen_name='四星KY', speech_kind='explicit'))[0], {'3661': '世芯-KY'}))

    def test_sound_like(self):
        for a, b in [('行程', '勤誠'), ('四星KY', '世芯-KY'), ('一頂', '宜鼎'), ('連電', '聯電'), ('事欣科', '世芯')]:
            self.assertTrue(s.sound_like(a, b), (a, b))
        for a, b in [('行程', '宜鼎'), ('四星KY', '亞德客-KY'), ('安權', '力旺'), ('順達', '台達電'), ('情成', '力積電')]:
            self.assertFalse(s.sound_like(a, b), (a, b))

    def test_misheard_needs_sound_or_stays_fuzzy(self):
        codes = {'1111': '勤誠', '2222': '宜鼎', '3333': '順達', '4444': '台達電'}
        ok = s.check_codes(parse(observation(heard='行程', screen_name='勤誠', speech_kind='misheard')), codes)[0]
        bad = s.check_codes(parse(observation(heard='行程', screen_code='2222', screen_name='宜鼎', speech_kind='misheard')), codes)[0]
        other = s.check_codes(parse(observation(heard='順達', screen_code='4444', screen_name='台達電', speech_kind='misheard')), codes)[0]
        self.assertEqual((ok['confidence'], bad['confidence'], other['confidence']), ('清楚', '模糊', '模糊'))
        self.assertIn('音不像', bad['note'])
        self.assertIn('另一檔股名', other['note'])

    def test_misheard_label_with_right_name_is_explicit(self):
        row = s.check_codes(parse(observation(said='570 以下買甲公司', heard='甲公司', speech_kind='misheard')), {'1111': '甲公司'})[0]
        self.assertTrue(s.explicit(row))

    def test_pronoun_never_explicit(self):
        row = s.check_codes(parse(observation()), {'1111': '甲公司'})[0]
        self.assertFalse(s.explicit(row))

    def test_dedupe_better_observation(self):
        first = parse(observation(confidence='模糊'))[0]
        second = parse(observation(second=25, visual_second=25))[0]
        self.assertEqual(s.dedupe([first, second])[0]['confidence'], '清楚')

    def test_different_utterance_kept(self):
        one = parse(observation())[0]
        two = parse(observation(second=22, visual_second=22, said='另一句獨立評論'))[0]
        self.assertEqual(len(s.dedupe([one, two])), 2)


class Consensus(unittest.TestCase):
    codes = {'1111': '甲公司', '2222': '乙公司', '3333': '丙公司'}

    def read(self, **extra):
        return s.check_codes(parse(observation(**extra)), self.codes)

    def test_both_clear_same_code_is_clear(self):
        got = s.consensus(self.read(), self.read(second=26, visual_second=26))
        self.assertEqual([(g['code'], g['confidence'], g['agreed']) for g in got], [('1111', '清楚', True)])

    def test_different_codes_are_fuzzy(self):
        got = s.consensus(self.read(), self.read(second=22, visual_second=22, screen_code='2222', screen_name='乙公司'))
        self.assertEqual([g['confidence'] for g in got], ['模糊', '模糊'])
        self.assertIn('兩次讀到不同股：1111／2222', got[0]['note'])

    def test_seen_once_is_kept_but_fuzzy(self):
        got = s.consensus(self.read(), [])
        self.assertEqual((len(got), got[0]['confidence']), (1, '模糊'))
        self.assertIn('只有一次讀到', got[0]['note'])

    def test_one_clear_with_same_code_is_clear(self):
        got = s.consensus(self.read(), self.read(second=50, visual_second=50, scene='presenter'))
        self.assertEqual((len(got), got[0]['confidence']), (1, '清楚'))

    def test_both_fuzzy_stays_fuzzy(self):
        got = s.consensus(self.read(scene='chat'), self.read(scene='presenter'))
        self.assertEqual((len(got), got[0]['confidence']), (1, '模糊'))

    def test_far_apart_same_code_not_paired(self):
        got = s.consensus(self.read(), self.read(second=90, visual_second=90, said='另一句'))
        self.assertEqual([g['agreed'] for g in got], [False, False])

    def test_no_code_moments_merge(self):
        blank = dict(screen_code='', screen_name='', confidence='沒有顯示', scene='presenter')
        got = s.consensus(self.read(**blank), self.read(second=25, visual_second=25, **blank))
        self.assertEqual(len(got), 1)

    def test_explicit_kept_for_filtering(self):
        said = dict(said='甲公司看起來不錯', heard='甲公司', speech_kind='explicit')
        got = s.consensus(self.read(**said), [])
        self.assertTrue(s.explicit(got[0]))


class Prompt(unittest.TestCase):
    def test_layout_and_patterns(self):
        p = s.prompt(900, 1800, [('嘉公司', '甲公司')])
        self.assertIn('左上角', s.LAYOUT)
        self.assertIn(s.LAYOUT, s.SYSTEM)
        self.assertIn('0:15:00', p)
        self.assertIn('F. 說自己的買賣', p)
        self.assertIn('「嘉公司」', p)
        self.assertNotIn('甲公司', p)  # 2026/12/01：只給聽到的詞，股名照畫面抄
        self.assertNotIn('之前確認過', s.prompt(0, 900))
        self.assertIn('只回 JSON 陣列', p)
        self.assertIn('不是整句', p)
        self.assertIn('scene', s.SYSTEM)

    def test_schema_bounds(self):
        sch = s.schema(900, 1800)
        self.assertEqual(sch['type'], 'array')
        self.assertIn('scene', sch['items']['required'])

    def test_sdk_schema_builds_without_request(self):
        from google.genai import types
        types.GenerateContentConfig(response_schema=s.schema(0, 900), response_mime_type='application/json')


class Vocabulary(unittest.TestCase):
    codes = {'1111': '甲公司'}

    def rows(self, **extra):
        return s.check_codes(parse(observation(heard='甲工司', speech_kind='misheard', **extra)), self.codes)

    def test_new_name_and_misheard(self):
        out = v.learn(self.rows(), [], code_names=self.codes)
        self.assertEqual([(x['類型'], x['聽到'], x['股名']) for x in out], [('新股名', '甲公司', '甲公司'), ('聽錯', '甲工司', '甲公司')])

    def test_known_name_not_relearned(self):
        self.assertEqual([x['類型'] for x in v.learn(self.rows(), ['甲公司'], code_names=self.codes)], ['聽錯'])

    def test_repeated_time_not_votes(self):
        out = v.learn(self.rows() * 4, [], code_names=self.codes)
        self.assertTrue(all(x['次數'] == 1 for x in out))

    def test_price_not_alias(self):
        rows = s.check_codes(parse(observation(heard='四千六', speech_kind='misheard')), self.codes)
        self.assertFalse(any(x['類型'] == '聽錯' for x in v.learn(rows, [], code_names=self.codes)))

    def test_spelling_variant_or_unlike_sound_not_learned(self):
        codes = {'1111': '甲公司-KY'}
        rows = s.check_codes(parse(observation(heard='甲公司', speech_kind='misheard')), codes)
        self.assertFalse(any(x['類型'] == '聽錯' for x in v.learn(rows, [], code_names=codes)))
        codes = {'1111': '宜鼎'}
        rows = s.check_codes(parse(observation(heard='行程', screen_name='宜鼎', speech_kind='misheard')), codes)
        self.assertEqual(v.learn(rows, ['宜鼎'], code_names=codes), [])

    def test_scene_blocks_learning(self):
        self.assertEqual(v.learn(self.rows(scene='chat'), [], code_names=self.codes), [])

    def test_real_other_stock_is_not_misheard(self):
        codes = {'1111': '甲公司', '2222': '嘉公司'}
        rows = s.check_codes(parse(observation(heard='嘉公司', speech_kind='misheard')), codes)
        self.assertFalse(any(x['類型'] == '聽錯' for x in v.learn(rows, [], code_names=codes)))

    def test_conflicting_approved_alias_suppressed(self):
        rows = [dict(類型='聽錯', 聽到='嘉公司', 股名=n, 狀態='已採用') for n in ('甲公司', '乙公司')]
        self.assertEqual(v.adopted(rows)[1], [])

    def test_later_rejection_revokes_adoption(self):
        rows = [dict(類型='聽錯', 聽到='嘉公司', 股名='甲公司', 狀態=st) for st in ('已採用', '不採用')]
        self.assertEqual(v.adopted(rows), ([], []))

    def test_adopted_names_and_pairs(self):
        rows = [{'類型': '新股名', '聽到': '丙公司', '股名': '丙公司', '狀態': '已採用'},
                {'類型': '聽錯', '聽到': '嘉公司', '股名': '甲公司', '狀態': '已採用'},
                {'類型': '聽錯', '聽到': '戊', '股名': '丁公司', '狀態': '待核對'}]
        self.assertEqual(v.adopted(rows), (['甲公司', '丙公司'], [('嘉公司', '甲公司')]))

    def test_pronouns(self):
        self.assertTrue(all(v.is_pronoun(w) for w in ('這一檔', '它', '這一支股票', '第二支', '')))
        self.assertFalse(any(v.is_pronoun(w) for w in ('嘉公司', '一頂', '行程')))

    def test_vocab_row_states(self):
        import screen_identify as si
        new = si.vocab_row({'類型': '新股名', '聽到': '甲公司', '股名': '甲公司'}, 'x', '2026/11/12')
        mis = si.vocab_row({'類型': '聽錯', '聽到': '嘉公司', '股名': '甲公司'}, 'x', '2026/11/12')
        self.assertEqual((new['狀態'], mis['狀態']), ('已採用', '待核對'))
        self.assertEqual(v.HEAD, LOG_TABS[v.TAB])


class Runtime(unittest.TestCase):
    def reader(self, directory, response=None, error=None):
        from screen_runtime import Reader
        r = Reader.__new__(Reader)

        def send(**kwargs):
            if error:
                raise error
            return response
        r.client = SimpleNamespace(models=SimpleNamespace(generate_content=send))
        r.models, r.used = ['test-model'], []
        r.attempts, r.last_send, r.deadline = 0, -1e9, time.monotonic() + 480
        r.max_calls, r.total_input, r.input_budget = 12, 0, 1800000
        r.thinking, r.resolution, r.fps, r.blocked, r.timeout = 'low', 'default', 0.5, False, 150
        r.path = Path(directory) / 'metrics.jsonl'
        return r

    def test_truncated_output_is_failure(self):
        with tempfile.TemporaryDirectory() as d:
            r = self.reader(d, SimpleNamespace(candidates=[SimpleNamespace(finish_reason='MAX_TOKENS')], text='{}', usage_metadata=None))
            with self.assertRaises(RuntimeError):
                r.read('https://www.youtube.com/watch?v=test', 0, 900)
            self.assertEqual(r.attempts, 1)

    def test_429_stops_the_round(self):
        error = type('QuotaError', (Exception,), {'code': 429})('private details must not be logged')
        with tempfile.TemporaryDirectory() as d:
            r = self.reader(d, error=error)
            r.waited_429 = True                         # 已經等過一次：這次 429 就停止本輪
            for start in (0, 900):
                with self.assertRaises(RuntimeError):
                    r.read('https://www.youtube.com/watch?v=test', start, start + 900)
            self.assertEqual(r.attempts, 1)
            self.assertNotIn('private details', r.path.read_text(encoding='utf-8'))

    def test_timeout_retried_once(self):
        calls = []

        def send(**kwargs):
            calls.append(kwargs['model'])
            if len(calls) == 1:
                raise TimeoutError('read timed out')
            return SimpleNamespace(candidates=[SimpleNamespace(finish_reason='STOP')], text='[]', usage_metadata=None)
        with tempfile.TemporaryDirectory() as d:
            r = self.reader(d)
            r.models = ['primary', 'fallback']
            r.client = SimpleNamespace(models=SimpleNamespace(generate_content=send))
            r.last_send = -1e9
            import screen_runtime
            orig, screen_runtime.time.sleep = screen_runtime.time.sleep, lambda x: None
            try:
                self.assertEqual(r.read('https://www.youtube.com/watch?v=test', 0, 900), '[]')
            finally:
                screen_runtime.time.sleep = orig
            self.assertEqual(calls, ['primary', 'fallback'])

    def test_tpm_wait(self):
        from screen_runtime import tpm_wait
        self.assertEqual(tpm_wait(100.0, [], 55000, 200000), 0)
        sent = [(50.0, 55000), (60.0, 55000), (70.0, 55000)]
        self.assertEqual(tpm_wait(100.0, sent, 55000, 200000), 10.0)   # 等到 50 秒那筆滿一分鐘
        self.assertEqual(tpm_wait(100.0, sent[1:], 55000, 200000), 0)

    def test_429_waits_once_then_retries(self):
        calls = []
        error = type('QuotaError', (Exception,), {'code': 429})('quota')

        def send(**kwargs):
            calls.append(kwargs['model'])
            if len(calls) == 1:
                raise error
            return SimpleNamespace(candidates=[SimpleNamespace(finish_reason='STOP')], text='[]', usage_metadata=None)
        with tempfile.TemporaryDirectory() as d:
            r = self.reader(d)
            r.models = ['primary', 'fallback']
            r.client = SimpleNamespace(models=SimpleNamespace(generate_content=send))
            r.deadline = time.monotonic() + 1000
            import screen_runtime
            orig, screen_runtime.time.sleep = screen_runtime.time.sleep, lambda x: None
            try:
                self.assertEqual(r.read('https://www.youtube.com/watch?v=test', 0, 900), '[]')
            finally:
                screen_runtime.time.sleep = orig
            self.assertEqual(calls, ['primary', 'fallback'])

    def test_budget_stops_before_network(self):
        with tempfile.TemporaryDirectory() as d:
            r = self.reader(d)
            r.attempts = r.max_calls
            with self.assertRaises(RuntimeError):
                r.read('https://www.youtube.com/watch?v=test', 0, 900)
            self.assertFalse(r.path.exists())

    def test_usage_metadata_saved(self):
        with tempfile.TemporaryDirectory() as d:
            r = self.reader(d, SimpleNamespace(candidates=[SimpleNamespace(finish_reason='STOP')], text='{}',
                                               usage_metadata=SimpleNamespace(prompt_token_count=10, candidates_token_count=5)))
            self.assertEqual(r.read('https://www.youtube.com/watch?v=test', 0, 900), '{}')
            row = json.loads(r.path.read_text(encoding='utf-8'))
            self.assertEqual((row['input_tokens'], row['output_tokens']), (10, 5))


class ReviewTools(unittest.TestCase):
    def test_day_rows(self):
        rows = [{'日期': '2026/11/12', '時間': '0:17:05'}, {'日期': '2026-11-11', '時間': '0:01:00'}, {'日期': '2026/11/12', '時間': ''}]
        self.assertEqual([r['_row'] for r in day_rows(rows, '2026/11/12')], [2, 4])
        self.assertEqual(LOG_TABS['畫面辨識'][:4], ['建立時間', '日期', '影片ID', '時間'])

    def test_parse_batch(self):
        self.assertEqual(parse_batch('0:03:17\t不需處理\t說明\n\n0:04:16\t網站已有'),
                         [('0:03:17', '不需處理', '說明'), ('0:04:16', '網站已有', '')])
        with self.assertRaises(SystemExit):
            parse_batch('0:03:17\t亂寫')

    def test_transcript_hint_is_soft(self):
        import transcript as tx
        tx._LEARNED[:], tx._MISHEARD[:] = ['丙公司'], [('嘉公司', '甲公司')]
        try:
            text = tx.vocabulary()
            self.assertIn('丙公司', text)
            self.assertIn('嘉公司→甲公司', text)
            self.assertIn('只供辨音參考', text)
            self.assertNotIn('請寫成右邊', text)
        finally:
            tx._LEARNED[:], tx._MISHEARD[:] = [], []


class ShownList(unittest.TestCase):
    """2026/12/07：畫面股票清單——不靠「這檔、它」，畫面出現過的個股都列；代號表核對、跨段合併、找出說法時刻沒抓到的。"""
    CODES = {'1111': '甲公司', '2222': '乙電', '3333': '丙科'}

    def test_parse_drops_bad_rows(self):
        text = json.dumps([
            {'from': '0:56:50', 'to': '0:56:58', 'screen_name': '甲公司', 'screen_code': '1111', 'scene': 'chart', 'confidence': '清楚'},
            {'from': '0:57:05', 'to': '0:57:00', 'screen_name': '乙電', 'screen_code': '2222', 'scene': 'chart', 'confidence': '清楚'},
            {'from': '0:10:00', 'to': '0:10:05', 'screen_name': '丙科', 'screen_code': '3333', 'scene': 'quote', 'confidence': '清楚'},
            {'from': '0:57:10', 'to': '0:57:20', 'screen_name': '加權指數', 'screen_code': '', 'scene': 'presenter', 'confidence': '清楚'},
            {'from': '0:57:30', 'to': '0:57:40', 'screen_name': '丙科', 'screen_code': '3333', 'scene': 'quote', 'confidence': '亂寫'},
        ], ensure_ascii=False)
        got, drops = s.parse_shown(text, 3300, 3600)
        self.assertEqual([g['code'] for g in got], ['1111', '3333'])
        self.assertEqual(got[1]['confidence'], '模糊')
        self.assertEqual(drops, {'時間不在本段': 2, '不是個股畫面': 1})
        self.assertEqual(s.parse_shown('不是 JSON', 0, 900), (None, {}))

    def test_check_never_rewrites(self):
        rows = s.check_shown([dict(start=1, end=5, code='1111', name='甲公司'), dict(start=6, end=9, code='2222', name='茂達'),
                              dict(start=10, end=12, code='9999', name='丁')], self.CODES)
        self.assertEqual([r['status'] for r in rows], ['verified', 'code_only', 'unverified'])
        self.assertEqual((rows[1]['name'], rows[1]['official']), ('茂達', '乙電'))

    def test_merge_across_segment_boundary(self):
        rows = s.merge_shown([dict(start=895, end=899, code='1111', name='甲', status='code_only'),
                              dict(start=900, end=930, code='1111', name='甲公司', status='verified'),
                              dict(start=980, end=990, code='1111', name='甲公司', status='verified'),
                              dict(start=931, end=940, code='', name='?', status='unverified')])
        self.assertEqual([(r['start'], r['end'], r['code']) for r in rows], [(895, 930, '1111'), (931, 940, ''), (980, 990, '1111')])
        self.assertEqual(rows[0]['status'], 'verified')

    def test_missing_lists_screen_only_codes_once(self):
        shown = s.check_shown([dict(start=1, end=20, code='1111', name='甲公司'), dict(start=30, end=40, code='2222', name='乙電'),
                               dict(start=50, end=60, code='2222', name='乙電'), dict(start=70, end=72, code='9999', name='丁')], self.CODES)
        self.assertEqual([m['code'] for m in s.shown_missing(shown, {'1111'})], ['2222'])

    def test_prompt_has_no_real_stock_names(self):
        text = s.SHOWN_SYSTEM + s.shown_prompt(3300, 3600)
        self.assertIn('名稱(代號)', text)
        self.assertFalse(re.search(r'\d{4}', text.replace('0:55:00', '').replace('1:00:00', '')))


class CodeAgreed(unittest.TestCase):
    """2026/12/07 管理者同意放寬：同一代號兩次不同讀取一致、前後 45 秒沒有別檔 → 清楚，名稱用代號表。
    案例取自 12/07 實跑紀錄（資通寫成志安、京元電子寫成金源電；聯發科／世芯-KY 同時間互相衝突；穩懋那兩列模型標了話題不同）。"""
    names = {'2471': '資通', '2454': '聯發科', '3661': '世芯-KY', '3105': '穩懋', '2449': '京元電子'}

    def row(self, sec, code, name, read='0#1', **extra):
        base = dict(sec=sec, time=s.hms(sec), code=code, name=name, heard='它', said='它今天跌停', confidence='模糊',
                    scene='chart', target_match='same', speech_kind='deictic', note='身分或話題待核對；左上角K線圖',
                    identity_verified=False, read=read)
        base.update(extra)
        return base

    def test_two_reads_same_code_upgrades_with_official_name(self):
        final = self.row(2950, '2471', '志安')
        obs = [self.row(2950, '2471', '志安', read='2700#1'), self.row(2949, '2471', '安安', read='cue2939')]
        out = s.code_agreed([final], obs, self.names)[0]
        self.assertEqual((out['confidence'], out['name'], out['code_agreed']), ('清楚', '資通', True))
        self.assertIn('畫面讀成志安', out['note'])
        self.assertNotIn('身分或話題待核對', out['note'])
        self.assertFalse(out['identity_verified'])      # 名稱沒對上：不自動學詞
        self.assertFalse(s.explicit(out))               # 照樣寫列給複核

    def test_uncertain_topic_counts_when_one_read_says_same(self):
        final = self.row(3259, '2449', '京元電子', target_match='uncertain', speech_kind='misheard', heard='金源電')
        obs = [self.row(3259, '2449', '京元電子', read='2700#1', target_match='uncertain'),
               self.row(3249, '2449', '金源電', read='cue3239')]
        self.assertEqual(s.code_agreed([final], obs, self.names)[0]['confidence'], '清楚')
        obs[1]['target_match'] = 'uncertain'
        self.assertEqual(s.code_agreed([final], obs, self.names)[0]['confidence'], '模糊')

    def test_single_read_or_same_read_twice_stays(self):
        final = self.row(3070, '3105', '桂盟')
        self.assertIs(s.code_agreed([final], [self.row(3070, '3105', '桂盟', read='2700#1')], self.names)[0], final)
        twice = [self.row(3070, '3105', '桂盟', read='2700#1'), self.row(3080, '3105', '穩懋', read='2700#1')]
        self.assertEqual(s.code_agreed([final], twice, self.names)[0]['confidence'], '模糊')

    def test_other_code_nearby_stays(self):
        final = self.row(2895, '2454', '聯發科')
        obs = [self.row(2895, '2454', '聯發科', read='2700#1'), self.row(2890, '2454', '聯發科', read='cue2880'),
               self.row(2895, '3661', '世芯-KY', read='2700#2')]
        self.assertEqual(s.code_agreed([final], obs, self.names)[0]['confidence'], '模糊')
        far = [o for o in obs if o['code'] == '2454'] + [self.row(2895 + 46, '3661', '世芯-KY', read='2700#2')]
        self.assertEqual(s.code_agreed([final], far, self.names)[0]['confidence'], '清楚')

    def test_different_topic_or_other_real_name_stays(self):
        final = self.row(3509, '3105', '穩懋', target_match='different')
        obs = [self.row(3509, '3105', '穩懋', read='cue3499', target_match='different'),
               self.row(3519, '3105', '穩懋', read='cue3509', target_match='different')]
        self.assertEqual(s.code_agreed([final], obs, self.names)[0]['confidence'], '模糊')
        final = self.row(3509, '3105', '穩懋', speech_kind='misheard', heard='聯發科')
        obs = [self.row(3509, '3105', '穩懋', read='2700#1'), self.row(3519, '3105', '穩懋', read='cue3509')]
        self.assertEqual(s.code_agreed([final], obs, self.names)[0]['confidence'], '模糊')

    def test_presenter_scene_unknown_code_and_clear_rows_untouched(self):
        presenter = self.row(2525, '2471', '資通', scene='presenter')
        unknown = self.row(2525, '9999', '某某')
        clear = self.row(2525, '2471', '資通', confidence='清楚')
        obs = [self.row(2525, c, n, read=r) for c, n in (('2471', '資通'), ('9999', '某某')) for r in ('a', 'b')]
        for it in (presenter, unknown, clear):
            self.assertIs(s.code_agreed([it], [o for o in obs if o['code'] == it['code']], self.names)[0], it)


    def test_read_video_applies_it_after_cue(self):
        import screen_identify as si

        def report(row, start, end):
            return json.dumps(dict(time_origin='video', coverage='complete', items=[row] if row else []), ensure_ascii=False)

        class Fake:
            calls = 0

            def read(self, url, start, end, learned=()):
                Fake.calls += 1
                row = observation(second=130, visual_second=130, screen_code='2471', screen_name='志安', confidence='模糊')
                return report(row if Fake.calls == 1 else None, start, end)

            def read_cue(self, url, start, end, learned=()):
                return report(observation(second=131, visual_second=131, screen_code='2471', screen_name='安安',
                                          confidence='模糊'), start, end)

        video = SimpleNamespace(id='x', duration_sec=600)
        items, errors = si.read_video(Fake(), video, [(0, 600)], [], self.names, [], '2026/12/07')
        self.assertEqual(errors, [])
        self.assertEqual([(i['code'], i['name'], i['confidence']) for i in items], [('2471', '資通', '清楚')])

class ShownOnly(unittest.TestCase):
    def test_chunks_split_each_segment(self):
        self.assertEqual(s.shown_chunks([(2640, 3540)], 450), [(2640, 3090), (3090, 3540)])
        self.assertEqual(s.shown_chunks([(0, 900), (900, 1000)], 0), [(0, 900), (900, 1000)])
        self.assertEqual(s.shown_chunks([(0, 1000)], 450), [(0, 450), (450, 900), (900, 1000)])

    def test_shown_only_requires_dry_run(self):
        import subprocess
        out = subprocess.run([sys.executable, str(HERE / 'screen_identify.py'), '--date', '2026/12/07', '--shown-only'],
                             capture_output=True, text=True, encoding='utf-8', env=dict(os.environ, PYTHONIOENCODING='utf-8'))
        self.assertNotEqual(out.returncode, 0)
        self.assertIn('--dry-run', out.stderr + out.stdout)

    def test_workflow_parses_only_value(self):
        text = (HERE.parent / '.github' / 'workflows' / 'screen-identify.yml').read_text(encoding='utf-8')
        self.assertIn('--shown-only', text)
        self.assertIn('SCREEN_SHOWN_FPS', text)
        self.assertIn('SCREEN_SHOWN_CHUNK', text)


class WindowReread(unittest.TestCase):
    """2026/12/07：指定片段重讀（--window）只供唯讀，格式與長度要擋。"""

    def test_parse(self):
        self.assertEqual(s.parse_window('0:55:50-0:58:50'), (3350, 3530))
        self.assertEqual(s.parse_window('55:50 ～ 58:50'), (3350, 3530))

    def test_bad_windows(self):
        for bad in ('', '0:55:50', '0:58:50-0:55:50', '0:10:00-0:40:00', 'a-b', '0:55:50-0:55:50'):
            with self.assertRaises(ValueError, msg=bad):
                s.parse_window(bad)

    def test_note_has_no_stock_names_and_asks_every_chart(self):
        note = s.window_note(3350, 3530)
        self.assertIn('每換一張', note)
        self.assertIn('0:55:50', note)
        self.assertFalse(re.search(r'\d{4}', note.replace('0:55:50', '').replace('0:58:50', '')))

    def test_window_requires_dry_run(self):
        import subprocess
        out = subprocess.run([sys.executable, str(HERE / 'screen_identify.py'), '--date', '2026/12/07', '--window', '0:55:50-0:58:50'],
                             capture_output=True, text=True, encoding='utf-8', env=dict(os.environ, PYTHONIOENCODING='utf-8'))
        self.assertNotEqual(out.returncode, 0)
        self.assertIn('--dry-run', out.stderr + out.stdout)


if __name__ == '__main__':
    unittest.main()
