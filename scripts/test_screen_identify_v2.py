"""選項 A（清單時間軸＋針對性高解析度覆核＋股價誤差驗證）離線測試與 12/07 實跑紀錄重播。

完全離線執行，不呼叫 Gemini、不連試算表、不依賴外部未安裝套件。
"""
import hashlib
import json
import os
import re
import sys
import unittest
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT), str(HERE), str(HERE / 'daily_review')]
os.environ.setdefault('GEMINI_API_KEY', 'offline')

import screen_contracts as s  # noqa: E402


CODES_1207 = {
    '2330': '台積電', '2308': '台達電', '2454': '聯發科', '3711': '日月光投控',
    '2313': '華通', '6285': '啟碁', '6245': '立端', '3491': '昇達科',
    '2471': '資通', '3532': '台勝科', '3105': '穩懋', '1802': '台玻',
    '1815': '富喬', '2449': '京元電子', '8046': '南電', '5269': '祥碩',
    '1325': '恆大', '2368': '金像電', '3661': '世芯-KY', '3017': '奇鋐',
}

# 示意用市場參考價（用於離線測試股價誤差比對邏輯）
PRICES_1207 = {
    '2330': 1050.0, '2308': 1080.0, '2454': 1420.0, '3711': 168.0,
    '2313': 78.5, '6285': 145.0, '6245': 88.0, '3491': 320.0,
    '2471': 62.0, '3532': 115.0, '3105': 132.0, '1802': 18.5,
    '1815': 26.8, '2449': 124.0, '8046': 165.0, '5269': 1850.0,
    '1325': 34.0, '2368': 245.0, '3661': 2950.0, '3017': 680.0,
}


class PromptAndLayout(unittest.TestCase):
    def test_layout_fixed_to_name_then_code_in_parens(self):
        self.assertIn('名稱(代號)', s.LAYOUT)
        self.assertNotIn('固定是「代號 名稱」', s.LAYOUT)

    def test_shown_prompts_have_no_four_digit_codes(self):
        for text in (s.SHOWN_SYSTEM, s.shown_prompt(2640, 3090), s.shown_verify_prompt(2870, 2885, [{}])):
            cleaned = re.sub(r'\d:\d{2}:\d{2}', '', text)
            self.assertFalse(re.search(r'\d{4}', cleaned), f'發現四位數可能誘導抄答案：{cleaned}')
        self.assertIn('screen_price', s.shown_prompt(2640, 3090))
        self.assertIn('anchor', s.shown_prompt(2640, 3090))
        self.assertIn('raw_title', s.shown_prompt(2640, 3090))


class PriceAndDistance(unittest.TestCase):
    def test_parse_price(self):
        self.assertEqual(s.parse_price('1,080'), 1080.0)
        self.assertEqual(s.parse_price('收 1080.5'), 1080.5)
        self.assertEqual(s.parse_price(78.5), 78.5)
        self.assertIsNone(s.parse_price(''))
        self.assertIsNone(s.parse_price('2026/12/07'))
        self.assertIsNone(s.parse_price('-10'))
        self.assertIsNone(s.parse_price('-10%'))
        self.assertIsNone(s.parse_price('9.8%'))
        self.assertIsNone(s.parse_price(True))

    def test_parse_price_drops_volume_and_index_numbers(self):
        # 12/07 前半段重跑 3.5 把成交量填進股價（42236、42354）；信驊 12/07 最高 11815 是真股價要留
        self.assertIsNone(s.parse_price('42236'))
        self.assertIsNone(s.parse_price(42354))
        self.assertIsNone(s.parse_price('42,434'))
        self.assertEqual(s.parse_price('11815'), 11815.0)
        self.assertLess(s.PRICE_MAX, 42236)
        # 15063（加權指數之類）留給 ±3% 區間擋：對台積電當日 2140–2235 一定不符
        self.assertIs(s.price_matches(15063, REFS_1207['2330'])[0], False)

    def test_prompts_pin_price_position(self):
        for text in (s.SHOWN_SYSTEM, s.shown_prompt(2640, 3090), s.shown_verify_prompt(2690, 2709)):
            self.assertIn('收', text)
            self.assertIn('成交量', text)
            self.assertIn('加權指數', text)
        for text in (s.shown_prompt(2640, 3090), s.shown_verify_prompt(2690, 2709)):
            self.assertIn('「收」字後面的數字', text)
            self.assertIn('右側緊鄰的成交價', text)
            self.assertIn('漲跌幅', text)

    def test_price_matches_catches_digit_confusion_and_popular_hallucination(self):
        # 台達電 2308 畫面 1080 vs 市場 1080 → 相符
        ok, diff = s.price_matches(1080, PRICES_1207['2308'])
        self.assertTrue(ok)
        self.assertEqual(diff, 0.0)
        # 若把 2308 誤讀成 2368（金像電 245），股價 1080 vs 245 → 立刻擋掉
        ok2, diff2 = s.price_matches(1080, PRICES_1207['2368'])
        self.assertFalse(ok2)
        self.assertGreater(diff2, 3.0)
        # 若把 6285（啟碁 145）誤讀成 6245（立端 88）→ 立刻擋掉
        ok3, _ = s.price_matches(145, PRICES_1207['6245'])
        self.assertFalse(ok3)
        # 容許 ±12%（例如盤中漲跌停 ±10%）
        ok4, _ = s.price_matches(1080 * 0.90, 1080, tolerance=0.12)
        self.assertTrue(ok4)

    def test_code_distance(self):
        self.assertEqual(s.code_distance('6285', '6245'), 1)
        self.assertEqual(s.code_distance('2308', '2368'), 1)
        self.assertEqual(s.code_distance('1802', '1892'), 1)
        self.assertEqual(s.code_distance('2330', '2330'), 0)
        self.assertIsNone(s.code_distance('2330', '0050A'))


class ParseAndVerifyWindows(unittest.TestCase):
    def test_parse_shown_keeps_price_anchor_and_raw_title(self):
        payload = json.dumps([{
            'from': '0:44:52', 'to': '0:46:01',
            'raw_title': '台達電(2308) 日線圖 2026/12/07 收 1080',
            'screen_name': '台積電', 'screen_code': '2308',
            'screen_price': '1,080', 'anchor': '台達電今天跌停買點來了',
            'scene': 'chart', 'confidence': '清楚', 'note': '左上角',
        }], ensure_ascii=False)
        got, drops = s.parse_shown(payload, 2640, 3090)
        self.assertEqual(drops, {})
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]['screen_price'], 1080.0)
        self.assertEqual(got[0]['anchor'], '台達電今天跌停買點來了')
        self.assertIn('台達電(2308)', got[0]['raw_title'])

    def test_chunk_boundary_and_short_duration_trigger_verify(self):
        # 0:51:30 = 3090s 是切段邊界，即使模型標 verified + 清楚（如 1325 恆大）也必須送高解析度覆核
        items = s.check_shown([
            dict(start=2640, end=2653, code='2330', name='台積電', scene='chart', confidence='清楚', screen_price=1.0),
            dict(start=2762, end=2782, code='2454', name='聯發科', scene='chart', confidence='清楚', screen_price=1.0),
            dict(start=3090, end=3094, code='1325', name='恆大', scene='chart', confidence='清楚', screen_price=1.0),
            dict(start=3096, end=3106, code='1802', name='台玻', scene='chart', confidence='清楚', screen_price=1.0),
        ], CODES_1207)
        # 2640 與 3090 是切段起點，都在邊界內；2762 與 3096 不需要覆核
        wins = s.shown_verify_windows(items, chunk_bounds=(2640, 3090), pad=3, max_span=25, limit=16, ceil=3540)
        covered_idx = {i for w in wins for i in w['idx']}
        self.assertIn(0, covered_idx)
        self.assertIn(2, covered_idx)
        self.assertNotIn(1, covered_idx)
        self.assertNotIn(3, covered_idx)


class ResolveShownRules(unittest.TestCase):
    def test_code_only_needs_high_res_and_price_to_become_clear(self):
        # 2449 畫面被聲音干擾寫成「金源電」
        stage_a = s.check_shown([
            dict(start=3231, end=3249, code='2449', name='金源電', screen_price=124.0, scene='chart', confidence='清楚'),
        ], CODES_1207)
        stage_b = [
            dict(start=3231, end=3249, code='2449', name='金源電', screen_price=124.0, scene='chart', confidence='清楚'),
        ]
        # 有市場價且相符 → 升為清楚（採代號表「京元電子」，且 identity_verified=False 不自動學詞）
        res_ok = s.resolve_shown(stage_a, stage_b, CODES_1207, market_prices=PRICES_1207)[0]
        self.assertEqual((res_ok['confidence'], res_ok['name'], res_ok['identity_verified']), ('清楚', '京元電子', False))
        self.assertFalse(res_ok['needs_price_check'])
        self.assertIn('股價相符', res_ok['verify_reason'])

        # 若尚未查價（market_prices={}）→ 維持模糊並標記 needs_price_check=True
        res_no_price = s.resolve_shown(stage_a, stage_b, CODES_1207, market_prices={})[0]
        self.assertEqual(res_no_price['confidence'], '模糊')
        self.assertTrue(res_no_price['needs_price_check'])

    def test_verified_hallucination_blocked_by_price_mismatch(self):
        # E2：低解析度把台達電(1080)看成 3661 世芯-KY(2950) 且名稱代號都吻合
        stage_a = s.check_shown([
            dict(start=2884, end=2903, code='3661', name='世芯-KY', screen_price=320.0, scene='chart', confidence='清楚'),
        ], CODES_1207)
        res = s.resolve_shown(stage_a, [], CODES_1207, market_prices=PRICES_1207)[0]
        self.assertEqual(res['confidence'], '模糊')
        self.assertTrue(res['needs_price_check'])
        self.assertIn('股價誤差', res['verify_reason'])

    def test_high_res_corrects_single_digit_error_6245_to_6285(self):
        stage_a = s.check_shown([
            dict(start=2877, end=2881, code='6245', name='', screen_price=145.0, scene='chart', confidence='模糊'),
        ], CODES_1207)
        stage_b = [
            dict(start=2877, end=2881, code='6285', name='啟碁', screen_price=145.0, scene='chart', confidence='清楚'),
        ]
        res = s.resolve_shown(stage_a, stage_b, CODES_1207, market_prices=PRICES_1207)[0]
        self.assertEqual((res['code'], res['name'], res['confidence'], res['identity_verified']), ('6285', '啟碁', '清楚', True))
        self.assertIn('單碼修正 6245→6285', res['verify_reason'])

    def test_boundary_hallucination_caught_when_high_res_returns_empty(self):
        stage_a = s.check_shown([
            dict(start=3090, end=3094, code='1325', name='恆大', scene='chart', confidence='清楚'),
        ], CODES_1207)
        res = s.resolve_shown(stage_a, [], CODES_1207, market_prices=PRICES_1207,
                              verified_windows=[{'start': 3087, 'end': 3098}])[0]
        self.assertEqual(res['confidence'], '模糊')
        self.assertTrue(res['dropped_by_verify'])
        self.assertIn('未見個股', res['verify_reason'])

    def test_fast_stock_switch_not_falsely_downgraded(self):
        # 0:51:31 台玻 → 0:51:36 富喬（只差 5 秒），新架構不該像舊版 neighbor_check/code_agreed 互相誤殺
        stage_a = s.check_shown([
            dict(start=3091, end=3095, code='1802', name='台玻', screen_price=18.5, scene='chart', confidence='清楚'),
            dict(start=3096, end=3114, code='1815', name='富喬', screen_price=26.8, scene='chart', confidence='清楚'),
        ], CODES_1207)
        stage_b = [
            dict(start=3091, end=3095, code='1802', name='台玻', screen_price=18.5, scene='chart', confidence='清楚'),
        ]
        res = s.resolve_shown(stage_a, stage_b, CODES_1207, market_prices=PRICES_1207,
                              verified_windows=[{'start': 3088, 'end': 3099}])
        self.assertEqual([r['confidence'] for r in res], ['清楚', '清楚'])


class TranscriptAnchorAlignment(unittest.TestCase):
    def test_align_shown_transcript_option_a(self):
        # 模擬約 62% 位置對應 0:44:52 / 1:11:46 的逐字稿比例
        raw = (
            '前面都在講加權指數與大盤看法。' * 12
            + '好來看一下，今天台達電跌停欸，畫給你們看月線買點來了。'
            + '接下來看聯發科，聯發科我仔細跟你講，還沒那麼快。'
            + '後面繼續講其他族群與結語提醒。' * 6
        )
        shown = [
            dict(start=2692, end=2761, code='2308', name='台達電', anchor='台達電跌停欸畫給你們看月線'),
            dict(start=2762, end=2783, code='2454', name='聯發科', anchor='聯發科我仔細跟你講還沒那麼快'),
        ]
        aligned = s.align_shown_transcript(shown, raw, duration=4306)
        self.assertIn('台達電跌停', aligned[0]['transcript_quote'])
        self.assertGreaterEqual(aligned[0]['transcript_score'], 0.5)
        self.assertIn('聯發科我仔細跟你講', aligned[1]['transcript_quote'])


class RealEvidenceReplay1207(unittest.TestCase):
    """讀交接包的 evidence/run-47789494162.txt 驗證覆核選段與合併的「流程串接」。
    注意：第二階段結果是模擬（照標準答案寫）、股價是示意值，所以這裡不證明準確度，只證明程式串得起來。"""

    def _parse_run_log(self, path):
        rows = []
        pat = re.compile(r'^\s+(\d+:\d{2}:\d{2})–(\d+:\d{2}:\d{2})\s+(chart|quote)\s+(\d{4,6})\s*(.*?)\s+(清楚|模糊)')
        for line in Path(path).read_text(encoding='utf-8').splitlines():
            m = pat.match(line)
            if m:
                a, b, scene, code, name, conf = m.groups()
                rows.append(dict(start=s.to_sec(a), end=s.to_sec(b), scene=scene, code=code,
                                 name=name.strip(), confidence=conf))
        return rows

    def test_replay_run_47789494162_verify_budget_and_resolution(self):
        log_path = ROOT / 'docs' / '畫面辨識交接' / 'evidence' / 'run-47789494162.txt'
        self.assertTrue(log_path.exists())
        raw_rows = self._parse_run_log(log_path)
        self.assertEqual(len(raw_rows), 22)

        checked = s.check_shown(raw_rows, CODES_1207)
        chunk_bounds = (3090,)  # 內部切段邊界（0:51:30）
        wins = s.shown_verify_windows(checked, chunk_bounds=chunk_bounds, pad=3, max_span=30, limit=16, ceil=3540)
        # 這份舊紀錄（清單模式）沒有股價欄：2026/12/07 起沒股價也要覆核，所以幾乎每列都排進來，limit 擋在 16 段
        covered = {i for w in wins for i in w['idx']}
        self.assertLessEqual(len(wins), 16)
        self.assertGreaterEqual(len(covered), 13)
        # 確認 0:51:30 的 1325 恆大（切段邊界幻覺）與 0:47:53 的 6245（誤讀 6285）都在覆核清單內
        covered_codes = {checked[i]['code'] for i in covered}
        self.assertIn('1325', covered_codes)
        self.assertIn('6245', covered_codes)

        # 模擬第二階段高解析度覆核回傳真實畫面結果（不含 1325 恆大，並把 6245 修正為 6285 啟碁）
        sim_verified = [
            dict(start=2640, end=2653, code='2330', name='台積電', screen_price=1050.0, scene='chart', confidence='清楚'),
            dict(start=2692, end=2762, code='2308', name='台達電', screen_price=1080.0, scene='quote', confidence='清楚'),
            dict(start=2782, end=2861, code='3711', name='日月光投控', screen_price=168.0, scene='chart', confidence='清楚'),
            dict(start=2861, end=2882, code='2313', name='華通', screen_price=78.5, scene='quote', confidence='清楚'),
            dict(start=2877, end=2881, code='6285', name='啟碁', screen_price=145.0, scene='chart', confidence='清楚'),
            dict(start=2882, end=2903, code='3491', name='昇達科', screen_price=320.0, scene='quote', confidence='清楚'),
            dict(start=2936, end=2954, code='2471', name='資通', screen_price=62.0, scene='quote', confidence='清楚'),
            dict(start=3026, end=3028, code='2471', name='資通', screen_price=62.0, scene='quote', confidence='清楚'),
            dict(start=3058, end=3066, code='2471', name='資通', screen_price=62.0, scene='quote', confidence='清楚'),
            dict(start=3067, end=3090, code='3105', name='穩懋', screen_price=132.0, scene='quote', confidence='清楚'),
            dict(start=3096, end=3106, code='1802', name='台玻', screen_price=18.5, scene='chart', confidence='清楚'),
            dict(start=3107, end=3112, code='1815', name='富喬', screen_price=26.8, scene='chart', confidence='清楚'),
            dict(start=3159, end=3163, code='2449', name='金源電', screen_price=124.0, scene='chart', confidence='清楚'),
            dict(start=3231, end=3249, code='2449', name='金源電', screen_price=124.0, scene='chart', confidence='清楚'),
            dict(start=3417, end=3427, code='2449', name='金源電', screen_price=124.0, scene='chart', confidence='清楚'),
        ]
        # 2026/12/07 起沒股價也排覆核，視窗比原本的模擬資料多：補上那幾段的模擬結果（照樣是管線測試，不是品質證據）
        sim_verified += [
            dict(start=2762, end=2782, code='2454', name='聯發科', screen_price=1420.0, scene='chart', confidence='清楚'),
            dict(start=3407, end=3416, code='5269', name='祥碩', screen_price=1850.0, scene='chart', confidence='清楚'),
            dict(start=3460, end=3539, code='2454', name='聯發科', screen_price=1420.0, scene='chart', confidence='清楚'),
        ]
        # 其餘仍沒模擬到、又被排進覆核的段（1325 恆大幻覺除外）照初掃代號補一筆，價位用示意行情
        for r in raw_rows:
            if r['code'] != '1325' and r['code'] in PRICES_1207 and not any(
                    s._overlaps(r['start'], r['end'], v['start'], v['end']) for v in sim_verified):
                sim_verified.append(dict(r, screen_price=PRICES_1207[r['code']]))
        ran = wins
        resolved = s.resolve_shown(checked, sim_verified, CODES_1207, market_prices=PRICES_1207,
                                   chunk_bounds=chunk_bounds, verified_windows=ran)
        clear_rows = [r for r in resolved if r['confidence'] == '清楚']
        dropped = [r for r in resolved if r['dropped_by_verify']]
        # 嚴格把關（2026/12/07）：這份舊紀錄的初掃沒有股價欄，模擬覆核也沒涵蓋的段讀不到畫面股價 → 維持模糊；
        # 有股價的 20 段才清楚。1325 恆大被高解析度覆核攔截（dropped_by_verify=True）。
        self.assertEqual(len(clear_rows), 20)
        self.assertTrue(all(r['screen_price'] for r in clear_rows))
        blurry = [(r['code'], r['verify_reason']) for r in resolved if r['confidence'] == '模糊' and not r['dropped_by_verify']]
        self.assertTrue(all('畫面沒讀到股價' in why for _, why in blurry), blurry)
        self.assertEqual([r['code'] for r in dropped], ['1325'])
        self.assertIn('6285', {r['code'] for r in clear_rows})
        self.assertNotIn('6245', {r['code'] for r in clear_rows})


class RuntimeHashAndEstimator(unittest.TestCase):
    def test_request_hash_includes_fps_and_resolution(self):
        src = (HERE / 'screen_runtime.py').read_text(encoding='utf-8')
        self.assertIn('[url, start, end, fps, res_mode, use, text, config]', src)
        self.assertIn('def shown_model(', src)
        self.assertIn("{'default': 70, 'low': 70, 'medium': 140, 'high': 280}", src)
        self.assertIn('def read_shown_verify(', src)


# 12/07 網站行情資料（apiGetBattleData，2026/12/07 收盤後讀）：前一交易日收盤、當天最低、最高、收盤。
REFS_1207 = {
    '2330': {'prev': 2260, 'low': 2140, 'high': 2235, 'last': 2140},
    '2308': {'prev': 1200, 'low': 1080, 'high': 1165, 'last': 1080},
    '3661': {'prev': 4220, 'low': 3885, 'high': 4255, 'last': 4085},
    '3491': {'prev': 1620, 'low': 1460, 'high': 1565, 'last': 1470},
    '3035': {'prev': 186.5, 'low': 169.5, 'high': 184.5, 'last': 178.5},
    '2471': {'prev': 87.5, 'low': 80.1, 'high': 94.3, 'last': 81.6},
    '3231': {'prev': 164, 'low': 154.5, 'high': 160.5, 'last': 157},
    '3105': {'prev': 584, 'low': 526, 'high': 574, 'last': 526},
    '2449': {'prev': 201, 'low': 181, 'high': 191.5, 'last': 181},
    '2313': {'prev': 217, 'low': 200.5, 'high': 222, 'last': 217},
}
NAMES = dict(CODES_1207, **{'3035': '智原', '3231': '緯創'})

# run 47796192456（3.5-flash-lite、7.5 分鐘、每秒一張）讀錯卻標「清楚」的 5 列；畫面股價是實看影片時該畫面真正的價位。
FAKE_CLEAR = [
    dict(start=2693, end=2697, code='2330', name='台積電', scene='quote', confidence='清楚', screen_price=1080.0),   # 台達電報價
    dict(start=2882, end=2902, code='3661', name='世芯-KY', scene='quote', confidence='清楚', screen_price=1510.0),  # 昇達科
    dict(start=2937, end=2954, code='3035', name='智原', scene='quote', confidence='清楚', screen_price=90.0),       # 資通
    dict(start=3068, end=3089, code='3231', name='緯創', scene='quote', confidence='清楚', screen_price=531.0),      # 穩懋
    dict(start=3324, end=3347, code='2330', name='台積電', scene='chart', confidence='清楚', screen_price=1080.0),   # 台達電示範
]


class FailClosed1207(unittest.TestCase):
    """2026/12/07 管理者核定嚴格把關：清楚一律要通過股價核對；覆核失敗降模糊；只有雙一致＋股價通過才可學詞。"""

    def resolve(self, rows, prices, **kw):
        return s.resolve_shown(s.check_shown([dict(r) for r in rows], NAMES), kw.pop('obs', []), NAMES,
                               market_prices=prices, **kw)

    def assert_all_blocked(self, res, reason):
        for r in res:
            self.assertEqual(r['confidence'], '模糊', (r['code'], r['verify_reason']))
            self.assertFalse(r['identity_verified'])
            self.assertIn(reason, r['verify_reason'])

    def test_no_price_table_blocks_all_five(self):
        self.assert_all_blocked(self.resolve(FAKE_CLEAR, {}), '行情查不到')

    def test_real_prices_block_all_five(self):
        res = self.resolve(FAKE_CLEAR, REFS_1207)
        self.assert_all_blocked(res, '股價誤差')
        self.assertTrue(all(r['needs_price_check'] for r in res))

    def test_failed_verify_blocks_even_when_price_would_match(self):
        # 模型連價位也跟著幻覺（剛好落在台積電當天區間），但涵蓋它的高解析度覆核失敗 → 仍模糊
        rows = [dict(r, screen_price=REFS_1207[r['code']]['last']) for r in FAKE_CLEAR]
        wins = [dict(start=r['start'] - 3, end=r['start'] + 15, idx=[i]) for i, r in enumerate(rows)]
        self.assert_all_blocked(self.resolve(rows, REFS_1207, failed_windows=wins), '高解析度覆核失敗')

    def test_missing_screen_price_blocks(self):
        rows = [dict(r, screen_price=None) for r in FAKE_CLEAR]
        self.assert_all_blocked(self.resolve(rows, REFS_1207), '畫面沒讀到股價')

    def test_blocked_rows_never_reach_vocab_learning(self):
        import vocab_learn as vl
        res = self.resolve(FAKE_CLEAR, {})
        rows = [dict(r, target_match='same', time=s.hms(r['start']), said='', heard='', speech_kind='deictic') for r in res]
        self.assertEqual(vl.learn(rows, known_names=[], code_names=NAMES), [])

    def test_true_rows_pass_and_only_double_match_may_learn(self):
        rows = [dict(start=2697, end=2761, code='2308', name='台達電', scene='chart', confidence='清楚', screen_price=1080.0),
                dict(start=3231, end=3249, code='2449', name='金源電', scene='chart', confidence='清楚', screen_price=185.0)]
        a, b = self.resolve(rows, REFS_1207)
        self.assertEqual((a['confidence'], a['identity_verified']), ('清楚', True))
        self.assertEqual((b['confidence'], b['name'], b['identity_verified']), ('清楚', '京元電子', False))
        self.assertIn('畫面讀成金源電', b['verify_reason'])

    def test_single_digit_fix_still_needs_price(self):
        row = dict(start=2877, end=2881, code='6245', name='', scene='chart', confidence='模糊', screen_price=None)
        obs = [dict(start=2877, end=2881, code='6285', name='啟碁', scene='chart', confidence='清楚', screen_price=None)]
        win = [dict(start=2874, end=2885, idx=[0])]
        res = self.resolve([row], dict(REFS_1207, **{'6285': {'prev': 207, 'low': 189, 'high': 205, 'last': 198}}),
                           obs=obs, verified_windows=win)[0]
        # 2026/12/08 嚴格改判：覆核那筆沒股價 → 不改判，原列 6245 維持模糊
        self.assertEqual((res['code'], res['confidence']), ('6245', '模糊'))
        self.assertNotIn('單碼修正', res['verify_reason'])
        self.assertIn('覆核另讀 6285（缺股價） 不採用', res['verify_reason'])
        obs[0]['screen_price'] = 198.0
        res = self.resolve([row], {'6285': {'prev': 207, 'low': 189, 'high': 205, 'last': 198}}, obs=obs, verified_windows=win)[0]
        self.assertEqual((res['code'], res['confidence'], res['identity_verified']), ('6285', '清楚', True))

    def test_day_range_3pct_blocks_similar_price_stock(self):
        # 2026/12/07 管理者：有當日高低就用 ±3%。京元電子（畫面 185）被讀成華通（當天 200.5–222）→ 擋成模糊
        row = [dict(start=3231, end=3249, code='2313', name='華通', scene='chart', confidence='清楚', screen_price=185.0)]
        res = self.resolve(row, REFS_1207)[0]
        self.assertEqual(res['confidence'], '模糊')
        self.assertIn('超出當日高低 ±3%', res['verify_reason'])

    def test_no_day_range_falls_back_to_prev_close_12pct(self):
        # 只有前一日收盤（11:30 前盤中報價還沒進來）→ 退回前收 ±12%，這時近價股擋不住（已知限制）
        prev_only = {'2313': {'prev': 217}, '2449': {'prev': 201}}
        row = [dict(start=3231, end=3249, code='2313', name='華通', scene='chart', confidence='清楚', screen_price=195.0)]
        res = self.resolve(row, prev_only)[0]
        self.assertEqual(res['confidence'], '清楚')
        self.assertIn('股價相符', res['verify_reason'])
        row[0]['screen_price'] = 185.0   # 離 217 有 14.7%
        res = self.resolve(row, prev_only)[0]
        self.assertEqual(res['confidence'], '模糊')
        self.assertIn('超出前收 ±12%', res['verify_reason'])


class PriceRecheck1207(unittest.TestCase):
    """2026/12/07 管理者「同意送覆核改判」：股價對不上的列一定送高解析度覆核；覆核讀到的別檔股價對得上那一檔才改判，改判後照樣過股價閘。"""
    NAMES = dict(CODES_1207, **{'2376': '技嘉', '3035': '智原', '3231': '緯創'})

    def resolve(self, rows, obs, wins, prices=REFS_1207):
        return s.resolve_shown(s.check_shown([dict(r) for r in rows], self.NAMES), obs, self.NAMES,
                               market_prices=prices, verified_windows=wins)

    def test_mismatch_rows_are_listed_but_missing_price_or_market_are_not(self):
        self.assertEqual(s.price_mismatches(FAKE_CLEAR, REFS_1207), {0, 1, 2, 3, 4})  # 五個假清楚都會送覆核
        rows = [dict(FAKE_CLEAR[0], screen_price=None), dict(FAKE_CLEAR[0], screen_price=2200.0)]
        self.assertEqual(s.price_mismatches(rows, REFS_1207), set())

    def test_long_clear_row_with_bad_price_is_forced_into_verify_first(self):
        rows = s.check_shown([dict(start=2693, end=2759, code='2330', name='台積電', scene='quote', confidence='清楚',
                                   screen_price=1080.0),
                              dict(start=3000, end=3004, code='2313', name='華通', scene='chart', confidence='模糊',
                                   screen_price=210.0)], self.NAMES)
        # 66 秒長段本來只排列尾抽查（優先級 3）
        self.assertEqual([(w['idx'], w['tail'], w['prio']) for w in s.shown_verify_windows(rows)],
                         [([0], [0], 3), ([1], [], 1)])
        bad = s.price_mismatches(rows, REFS_1207)
        self.assertEqual(bad, {0})
        wins = s.shown_verify_windows(rows, force=bad)
        self.assertEqual([(w['idx'], w['prio']) for w in wins], [([0], 0), ([0], 3), ([1], 1)])
        self.assertEqual([(w['idx'], w['prio']) for w in s.shown_verify_windows(rows, force=bad, limit=1)], [([0], 0)])

    def test_tsmc_1080_switches_to_delta_when_verify_sees_2308_at_1080(self):
        # 12/07 Exp-3：0:44:53–0:45:59 讀成 2330 @1080，其實是台達電；覆核窗只看前 19 秒，蓋不到一半也要能改判
        row = dict(start=2693, end=2759, code='2330', name='台積電', scene='quote', confidence='清楚', screen_price=1080.0)
        obs = [dict(start=2693, end=2709, code='2308', name='台達電', scene='quote', confidence='清楚', screen_price=1080.0)]
        res = self.resolve([row], obs, [dict(start=2690, end=2709, idx=[0])])[0]
        self.assertEqual((res['code'], res['confidence'], res['identity_verified']), ('2308', '清楚', True))
        self.assertIn('高解析度改判 2330→2308', res['verify_reason'])

    def test_wenmao_and_huatong_recovered_by_price(self):
        rows = [dict(start=3067, end=3090, code='2376', name='技嘉', scene='quote', confidence='清楚', screen_price=531.0),
                dict(start=2862, end=2881, code='2330', name='台積電', scene='quote', confidence='清楚', screen_price=210.0)]
        obs = [dict(start=3068, end=3080, code='3105', name='穩懋', scene='quote', confidence='清楚', screen_price=531.0),
               dict(start=2862, end=2874, code='2313', name='華通', scene='quote', confidence='清楚', screen_price=210.0)]
        wins = [dict(start=3064, end=3083, idx=[0]), dict(start=2859, end=2878, idx=[1])]
        a, b = self.resolve(rows, obs, wins)
        self.assertEqual((a['code'], a['confidence']), ('3105', '清楚'))
        self.assertEqual((b['code'], b['confidence']), ('2313', '清楚'))

    def test_other_code_whose_price_also_fails_does_not_switch(self):
        row = dict(start=2693, end=2759, code='2330', name='台積電', scene='quote', confidence='清楚', screen_price=1080.0)
        obs = [dict(start=2693, end=2709, code='2449', name='京元電子', scene='quote', confidence='清楚', screen_price=1080.0)]
        res = self.resolve([row], obs, [dict(start=2690, end=2709, idx=[0])])[0]
        self.assertEqual((res['code'], res['confidence']), ('2330', '模糊'))
        self.assertIn('股價誤差', res['verify_reason'])

    def test_switched_code_without_market_data_stays_blurry(self):
        row = dict(start=2693, end=2759, code='2330', name='台積電', scene='quote', confidence='清楚', screen_price=1080.0)
        obs = [dict(start=2693, end=2709, code='2308', name='台達電', scene='quote', confidence='清楚', screen_price=1080.0)]
        prices = {k: v for k, v in REFS_1207.items() if k != '2308'}
        res = self.resolve([row], obs, [dict(start=2690, end=2709, idx=[0])], prices)[0]
        self.assertEqual((res['code'], res['confidence']), ('2330', '模糊'))

    def test_correct_row_not_switched_by_short_neighbour_hit(self):
        # 快切股保護：本列股價本來就對，覆核在邊上看到別檔幾秒，不改判
        row = dict(start=2697, end=2761, code='2308', name='台達電', scene='chart', confidence='清楚', screen_price=1080.0)
        obs = [dict(start=2697, end=2709, code='2308', name='台達電', scene='chart', confidence='清楚', screen_price=1080.0),
               dict(start=2755, end=2761, code='2454', name='聯發科', scene='chart', confidence='清楚', screen_price=3810.0)]
        res = self.resolve([row], obs, [dict(start=2694, end=2713, idx=[0])])[0]
        self.assertEqual((res['code'], res['confidence']), ('2308', '清楚'))


class StrictSwitch1208(unittest.TestCase):
    """2026/12/08 管理者：改判（含單碼修正）只採「覆核名稱代號雙一致＋自身股價通過新代號行情」的讀數；
    其餘別檔讀數是雜訊，不改判、也不把通過股價核對的列降成模糊。行情是 12/02 網站 Worker 的實際資料。"""
    NAMES = {'2337': '旺宏', '3529': '力旺', '5289': '宜鼎', '3289': '宜特', '6245': '立端', '6285': '啟碁',
             '2880': '華南金', '2881': '富邦金', '3231': '緯創', '2603': '長榮', '2454': '聯發科'}
    R1202 = {'2337': {'prev': 74.2, 'low': 69.8, 'high': 77, 'last': 71},
             '3529': {'prev': 2255, 'low': 2140, 'high': 2375, 'last': 2170},
             '5289': {'prev': 888, 'low': 868, 'high': 934, 'last': 874},
             '2880': {'prev': 42.05, 'low': 41.4, 'high': 42.6, 'last': 41.85}}
    R6285 = {'6285': {'prev': 150, 'low': 142, 'high': 151, 'last': 145}, '6245': {'prev': 96, 'low': 93, 'high': 99, 'last': 95}}

    def resolve(self, rows, obs, prices, wins=None):
        wins = wins if wins is not None else [dict(start=rows[0]['start'] - 3, end=rows[0]['end'] + 4, idx=[0])]
        return s.resolve_shown(s.check_shown([dict(r) for r in rows], self.NAMES), [dict(o) for o in obs], self.NAMES,
                               market_prices=prices, verified_windows=wins)

    def test_macronix_not_switched_by_hallucinated_emp_at_72(self):
        # 12/02 0:59:02–0:59:06：清單讀對旺宏 2337 @72，覆核在 4 秒快切編成「力旺(3529)」@72（力旺當天 2140–2375）
        row = dict(start=3542, end=3546, code='2337', name='旺宏', scene='chart', confidence='清楚', screen_price=72.0)
        obs = [dict(start=3542, end=3546, code='3529', name='力旺', scene='chart', confidence='清楚', screen_price=72.0)]
        res = self.resolve([row], obs, self.R1202)[0]
        self.assertEqual((res['code'], res['confidence'], res['identity_verified']), ('2337', '清楚', True))
        self.assertNotIn('corrected_from', res)
        self.assertIn('覆核另讀 3529（股價 72 不符） 不採用', res['verify_reason'])

    def test_innodisk_not_single_digit_fixed_to_3289_without_valid_price(self):
        row = dict(start=3397, end=3458, code='5289', name='宜鼎', scene='quote', confidence='清楚', screen_price=883.0)
        obs = [dict(start=3440, end=3455, code='3289', name='碩禾', scene='chart', confidence='清楚', screen_price=883.0)]
        # 3289 查無行情（12/02 實況）→ 不改判，宜鼎自己的股價通過 → 清楚
        res = self.resolve([row], obs, self.R1202, wins=[dict(start=3440, end=3470, idx=[0])])[0]
        self.assertEqual((res['code'], res['confidence']), ('5289', '清楚'))
        self.assertIn('覆核另讀 3289（查無行情） 不採用', res['verify_reason'])
        # 3289 有行情但股價不符 → 一樣不改判
        prices = dict(self.R1202, **{'3289': {'prev': 120, 'low': 115, 'high': 124, 'last': 118}})
        res = self.resolve([row], obs, prices, wins=[dict(start=3440, end=3470, idx=[0])])[0]
        self.assertEqual((res['code'], res['confidence']), ('5289', '清楚'))
        # 覆核那筆沒讀到股價 → 一樣不改判
        obs[0]['screen_price'] = None
        res = self.resolve([row], obs, prices, wins=[dict(start=3440, end=3470, idx=[0])])[0]
        self.assertEqual(res['code'], '5289')

    def test_single_digit_switch_only_with_verified_and_price(self):
        row = dict(start=2877, end=2881, code='6245', name='', scene='chart', confidence='模糊', screen_price=None)
        good = dict(start=2877, end=2881, code='6285', name='啟碁', scene='chart', confidence='清楚', screen_price=145.0)
        res = self.resolve([row], [good], self.R6285)[0]
        self.assertEqual((res['code'], res['name'], res['confidence'], res['identity_verified']), ('6285', '啟碁', '清楚', True))
        self.assertIn('單碼修正 6245→6285', res['verify_reason'])
        # 名稱沒對上（code_only）→ 股價對也不改判，且這是有效反證 → 留模糊並寫明
        res = self.resolve([row], [dict(good, name='啟基')], self.R6285)[0]
        self.assertEqual((res['code'], res['confidence']), ('6245', '模糊'))
        self.assertIn('名稱代號未雙一致，不改判', res['verify_reason'])
        # 股價超出 ±3% 或缺股價 → 不改判
        for sp in (170.0, None):
            res = self.resolve([row], [dict(good, screen_price=sp)], self.R6285)[0]
            self.assertEqual((res['code'], res['confidence']), ('6245', '模糊'))

    def test_noise_never_blocks_but_valid_code_only_diff_does(self):
        row = dict(start=6103, end=6108, code='2881', name='富邦金', scene='chart', confidence='清楚', screen_price=12460.0)
        obs = [dict(start=6103, end=6108, code='2880', name='華金', scene='chart', confidence='清楚', screen_price=41.4)]
        res = self.resolve([row], obs, self.R1202)[0]
        self.assertEqual((res['code'], res['confidence']), ('2881', '模糊'))
        self.assertIn('同區段高解析度另見 2880', res['verify_reason'])

    def test_tail_split_needs_verified_name(self):
        row = dict(start=2844, end=3090, code='8299', name='群聯', scene='chart', confidence='清楚', screen_price=1825.0)
        names = dict(self.NAMES, **{'8299': '群聯'})
        prices = {'8299': {'prev': 1850, 'low': 1790, 'high': 1860, 'last': 1815},
                  '2454': {'prev': 4050, 'low': 3950, 'high': 4080, 'last': 4000}}
        obs = [dict(start=3072, end=3090, code='2454', name='聯詠', scene='chart', confidence='清楚', screen_price=4000.0)]
        res = s.resolve_shown(s.check_shown([row], names), obs, names, market_prices=prices,
                              verified_windows=[dict(start=3072, end=3091, idx=[0], tail=[0])])
        self.assertEqual([(r['code'], r['end']) for r in res], [('8299', 3090)])

    def test_verify_prompt_gives_no_count_and_forbids_memory_names(self):
        p = s.shown_verify_prompt(3528, 3550, candidates=[{}, {}, {}, {}])
        self.assertNotIn('約有', p)
        self.assertIn('不要依記憶', p)
        self.assertIn('不要湊數', p)

    def test_merge_only_with_adjacent_row(self):
        # 12/02 宜鼎長列：0:58:51 讀成 5289 @2230、中間 3231／2603／2337、0:59:07 起 5289。2026/12/08 起不跨別檔合併
        rows = [dict(start=3531, end=3533, code='5289', name='宜鼎', screen_price=2230.0),
                dict(start=3534, end=3536, code='3231', name='緯創'),
                dict(start=3537, end=3541, code='2603', name='長榮'),
                dict(start=3542, end=3546, code='2337', name='緯創'),
                dict(start=3547, end=3702, code='5289', name='宜鼎', screen_price=880.0)]
        out = s.merge_shown(rows)
        self.assertEqual([(r['start'], r['end'], r.get('screen_price')) for r in out if r['code'] == '5289'],
                         [(3531, 3533, 2230.0), (3547, 3702, 880.0)])
        self.assertEqual(len(out), 5)

    def test_merge_still_joins_across_chunk_boundary(self):
        rows = [dict(start=3060, end=3089, code='2454', name='聯發科', screen_price=4000.0, status='verified'),
                dict(start=3090, end=3110, code='2454', name='聯發科', screen_price=4010.0, status='verified')]
        out = s.merge_shown(rows)
        self.assertEqual([(r['start'], r['end'], r['screen_price']) for r in out], [(3060, 3110, 4000.0)])

    def test_merge_takes_later_price_when_later_read_is_better(self):
        # 前一列名稱沒對上（code_only）、後一列雙一致 → 採後一列的股價；前一列沒股價也採後一列
        rows = [dict(start=100, end=110, code='5289', name='宜頂', screen_price=2230.0, status='code_only'),
                dict(start=111, end=140, code='5289', name='宜鼎', screen_price=880.0, status='verified')]
        out = s.merge_shown(rows)
        self.assertEqual([(r['end'], r['screen_price'], r['status'], r['name']) for r in out], [(140, 880.0, 'verified', '宜鼎')])
        rows = [dict(start=100, end=110, code='5289', name='宜鼎', screen_price=None, status='verified'),
                dict(start=111, end=140, code='5289', name='宜鼎', screen_price=881.0, status='verified')]
        self.assertEqual(s.merge_shown(rows)[0]['screen_price'], 881.0)
        rows[0]['screen_price'] = 879.0      # 兩列都雙一致、前一列有價 → 保留前一列
        self.assertEqual(s.merge_shown(rows)[0]['screen_price'], 879.0)

    def test_same_code_short_name_upgrades_with_official_name(self):
        # 初掃與覆核都讀 2880、名稱寫成「華金」：同代號＋股價通過 → 清楚、名稱用代號表，不學詞
        row = dict(start=6104, end=6108, code='2880', name='華金', scene='chart', confidence='清楚', screen_price=41.4)
        obs = [dict(row)]
        res = self.resolve([row], obs, self.R1202)[0]
        self.assertEqual((res['code'], res['name'], res['confidence'], res['identity_verified']),
                         ('2880', '華南金', '清楚', False))
        self.assertIn('畫面讀成華金', res['verify_reason'])


class MidCheck1208(unittest.TestCase):
    """2026/12/08 管理者：≥ 120 秒的列加一個中段抽查窗（優先級 4）；讀到雙一致＋股價通過的新個股就在中段切開。"""
    NAMES = {'8299': '群聯', '2454': '聯發科'}
    P = {'8299': {'prev': 1850, 'low': 1790, 'high': 1860, 'last': 1815},
         '2454': {'prev': 4050, 'low': 3950, 'high': 4080, 'last': 4000}}
    ROW = dict(start=2844, end=3090, code='8299', name='群聯', scene='chart', confidence='清楚', screen_price=1825.0)
    MID = dict(start=2958, end=2977, idx=[0], tail=[], mid=[0])
    TAIL = dict(start=3072, end=3091, idx=[0], tail=[0], mid=[])

    def resolve(self, obs, ok=(), failed=()):
        return s.resolve_shown(s.check_shown([dict(self.ROW)], self.NAMES), [dict(o) for o in obs], self.NAMES,
                               market_prices=self.P, verified_windows=list(ok), failed_windows=list(failed))

    def test_window_sizes_by_span(self):
        rows = s.check_shown([dict(self.ROW, end=2844 + 119), dict(self.ROW, start=4000, end=4120)], self.NAMES)
        wins = s.shown_verify_windows(rows)
        self.assertEqual([(w['tail'], w['mid'], w['prio']) for w in wins],
                         [([0], [], 3), ([], [1], 4), ([1], [], 3)])
        # 額度不夠時中段（優先級 4）最先被捨
        self.assertEqual([w['prio'] for w in s.shown_verify_windows(rows, limit=2)], [3, 3])

    def test_mid_hit_splits_row(self):
        obs = [dict(start=2960, end=2975, code='2454', name='聯發科', scene='chart', confidence='清楚', screen_price=4000.0)]
        res = self.resolve(obs, ok=[self.MID])
        self.assertEqual([(r['code'], r['start'], r['end'], r['confidence']) for r in res],
                         [('8299', 2844, 2959, '清楚'), ('2454', 2960, 3090, '清楚')])
        self.assertIn('中段抽查：0:49:20 起換成 2454', res[0]['verify_reason'])
        self.assertIn('中段抽查切出（原列 8299）', res[1]['verify_reason'])

    def test_mid_hit_then_tail_back_to_original(self):
        obs = [dict(start=2960, end=2975, code='2454', name='聯發科', scene='chart', confidence='清楚', screen_price=4000.0),
               dict(start=3072, end=3090, code='8299', name='群聯', scene='chart', confidence='清楚', screen_price=1820.0)]
        res = self.resolve(obs, ok=[self.MID, self.TAIL])
        self.assertEqual([(r['code'], r['start'], r['end']) for r in res],
                         [('8299', 2844, 2959), ('2454', 2960, 3071), ('8299', 3072, 3090)])
        self.assertIn('中段抽查後換回（中間是 2454）', res[2]['verify_reason'])

    def test_mid_needs_verified_and_price(self):
        for bad in (dict(name='聯詠'), dict(screen_price=1825.0), dict(screen_price=None)):
            obs = [dict(dict(start=2960, end=2975, code='2454', name='聯發科', scene='chart', confidence='清楚',
                             screen_price=4000.0), **bad)]
            res = self.resolve(obs, ok=[self.MID])
            self.assertEqual([(r['code'], r['end']) for r in res], [('8299', 3090)], bad)

    def test_mid_failure_or_empty_does_not_block_row(self):
        res = self.resolve([], failed=[self.MID])[0]
        self.assertEqual(res['confidence'], '清楚')
        self.assertIn('中段抽查失敗', res['verify_reason'])
        res = self.resolve([], ok=[self.MID])[0]
        self.assertEqual((res['confidence'], res['dropped_by_verify']), ('清楚', False))
        obs = [dict(start=2960, end=2975, code='8299', name='群聯', scene='chart', confidence='清楚', screen_price=1820.0)]
        res = self.resolve(obs, ok=[self.MID])[0]
        self.assertTrue(res.get('mid_checked'))


class Replay1202Strict(unittest.TestCase):
    """docs/畫面辨識交接/evidence/replay-1202.json：從 run 47818546217＋47824012864 重建的 resolve_shown 輸入（覆核讀數照紀錄）。
    舊規則重播與兩次實跑逐列一致（7/21）；新規則下限 7/21、上限 9/21（清單股價未知的兩列當成覆核讀到的價），假清楚都是 0。"""

    def test_replay_counts(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'docs' / '畫面辨識交接' / 'tools'))
        import replay_1202 as rp
        for bound, want in (('lower', 7), ('upper', 9)):
            rows = rp.resolve(bound)
            ok, fake = rp.score(rows)
            self.assertEqual((len(ok), len(fake)), (want, 0), bound)
        rows = {(s.hms(r['start']), r['code']): r for r in rp.resolve('upper')}
        self.assertEqual(rows[('0:59:02', '2337')]['confidence'], '清楚')
        self.assertEqual(rows[('0:56:37', '5289')]['confidence'], '清楚')
        self.assertEqual(rows[('0:58:51', '5289')]['confidence'], '模糊')


class TailAndPrice1207(unittest.TestCase):
    """2026/12/07 管理者四項規格：長段列尾換股切開、沒股價送覆核補讀、503 熔斷與有效／總嘗試分開。"""
    NAMES = dict(CODES_1207, **{'3443': '創意', '2880': '華南金', '2887': '台新新光金', '8299': '群聯', '2344': '華邦電'})
    P1202 = {'8299': {'prev': 1850, 'low': 1790, 'high': 1860, 'last': 1815},
             '2454': {'prev': 4050, 'low': 3950, 'high': 4080, 'last': 4000}}

    def test_long_row_gets_tail_window_with_lowest_priority(self):
        rows = s.check_shown([dict(start=2844, end=3090, code='8299', name='群聯', scene='chart', confidence='清楚',
                                   screen_price=1825.0)], self.NAMES)
        wins = s.shown_verify_windows(rows)
        # 2026/12/08：≥ 120 秒再加中段抽查窗（優先級 4）
        self.assertEqual([(w['start'], w['end'], w['tail'], w['mid'], w['prio']) for w in wins],
                         [(2958, 2977, [], [0], 4), (3072, 3091, [0], [], 3)])
        short = s.check_shown([dict(start=2844, end=2900, code='8299', name='群聯', scene='chart', confidence='清楚',
                                    screen_price=1825.0)], self.NAMES)
        self.assertEqual(s.shown_verify_windows(short), [])

    def test_tail_window_splits_qunlian_and_inserts_mediatek(self):
        # 12/02：群聯 0:47:24–0:51:30（2844–3090），0:50:44（3044）起其實是聯發科
        row = dict(start=2844, end=3090, code='8299', name='群聯', scene='chart', confidence='清楚', screen_price=1825.0)
        obs = [dict(start=3072, end=3090, code='2454', name='聯發科', scene='chart', confidence='清楚', screen_price=4000.0)]
        obs[0]['start'] = 3072
        tail_win = [dict(start=3072, end=3091, idx=[0], tail=[0])]
        res = s.resolve_shown(s.check_shown([row], self.NAMES), obs, self.NAMES, market_prices=self.P1202,
                              verified_windows=tail_win)
        self.assertEqual([(r['code'], r['start'], r['end'], r['confidence']) for r in res],
                         [('8299', 2844, 3071, '清楚'), ('2454', 3072, 3090, '清楚')])
        self.assertIn('列尾覆核：0:51:12 起換成 2454（換股點可能更早）', res[0]['verify_reason'])
        self.assertIn('列尾覆核切出（原列 8299）', res[1]['verify_reason'])
        self.assertTrue(res[1]['identity_verified'])

    def test_tail_split_needs_price_and_back_half(self):
        row = dict(start=2844, end=3090, code='8299', name='群聯', scene='chart', confidence='清楚', screen_price=1825.0)
        win = [dict(start=3072, end=3091, idx=[0], tail=[0])]
        wrong_price = [dict(start=3072, end=3090, code='2454', name='聯發科', scene='chart', confidence='清楚', screen_price=1825.0)]
        res = s.resolve_shown(s.check_shown([row], self.NAMES), wrong_price, self.NAMES, market_prices=self.P1202,
                              verified_windows=win)
        self.assertEqual([(r['code'], r['end']) for r in res], [('8299', 3090)])
        front = [dict(start=2850, end=2860, code='2454', name='聯發科', scene='chart', confidence='清楚', screen_price=4000.0)]
        res = s.resolve_shown(s.check_shown([row], self.NAMES), front, self.NAMES, market_prices=self.P1202)
        self.assertEqual(len(res), 1)

    def test_tail_same_code_marks_checked_and_failed_tail_is_noted(self):
        row = dict(start=2844, end=3090, code='8299', name='群聯', scene='chart', confidence='清楚', screen_price=1825.0)
        same = [dict(start=3072, end=3090, code='8299', name='群聯', scene='chart', confidence='清楚', screen_price=1815.0)]
        win = [dict(start=3072, end=3091, idx=[0], tail=[0])]
        res = s.resolve_shown(s.check_shown([row], self.NAMES), same, self.NAMES, market_prices=self.P1202,
                              verified_windows=win)[0]
        self.assertEqual((res['confidence'], res.get('tail_checked')), ('清楚', True))
        res = s.resolve_shown(s.check_shown([row], self.NAMES), [], self.NAMES, market_prices=self.P1202,
                              failed_windows=win)[0]
        self.assertEqual((res['confidence'], res.get('tail_checked')), ('清楚', False))
        self.assertIn('列尾覆核失敗', res['verify_reason'])

    def test_missing_price_goes_to_verify_and_high_res_price_upgrades(self):
        rows = s.check_shown([dict(start=2701, end=2710, code='2344', name='華邦電', scene='chart', confidence='清楚',
                                   screen_price=None)], self.NAMES)
        self.assertTrue(s.shown_needs_verify(rows[0]))
        self.assertEqual([w['prio'] for w in s.shown_verify_windows(rows)], [1])
        prices = {'2344': {'prev': 125, 'low': 118, 'high': 126, 'last': 118.5}}
        res = s.resolve_shown(rows, [], self.NAMES, market_prices=prices)[0]
        self.assertEqual(res['confidence'], '模糊')
        obs = [dict(start=2701, end=2708, code='2344', name='華邦電', scene='chart', confidence='清楚', screen_price=118.5)]
        res = s.resolve_shown(rows, obs, self.NAMES, market_prices=prices,
                              verified_windows=[dict(start=2698, end=2714, idx=[0], tail=[])])[0]
        self.assertEqual((res['confidence'], res['identity_verified'], res['screen_price']), ('清楚', True, 118.5))
        obs[0]['screen_price'] = 135.0       # 補讀到的價位超出 ±3% → 照樣模糊
        res = s.resolve_shown(rows, obs, self.NAMES, market_prices=prices,
                              verified_windows=[dict(start=2698, end=2714, idx=[0], tail=[])])[0]
        self.assertEqual(res['confidence'], '模糊')

    def test_prompts_have_tail_rule_and_chart_price_order(self):
        p = s.shown_prompt(2820, 3270)
        self.assertIn('to 必須停在畫面切走的前一秒', p)
        self.assertIn('超過 1 分鐘', p)
        for text in (p, s.shown_verify_prompt(2690, 2709)):
            self.assertIn('「開」「高」「低」', text)
            self.assertIn('價格軸', text)
            self.assertIn('均線', text)
        self.assertIn('價格軸', s.SHOWN_SYSTEM)


class Breaker503(unittest.TestCase):
    def reader(self, d, send, max_calls=4, max_attempts=None):
        from screen_runtime import Reader
        r = Reader.__new__(Reader)
        r.client = SimpleNamespace(models=SimpleNamespace(generate_content=send))
        r.models, r.used = ['primary', 'fallback'], []
        r.attempts, r.last_send, r.deadline = 0, -1e9, time.monotonic() + 10000
        r.max_calls, r.total_input, r.input_budget = max_calls, 0, 10 ** 9
        r.max_attempts = max_attempts or max_calls + 8
        r.effective, r.consec_503, r.breaker_until = 0, {}, {}
        r.thinking, r.resolution, r.fps, r.blocked, r.timeout = 'low', 'default', 1.0, False, 150
        r.path = Path(d) / 'metrics.jsonl'
        return r

    def run_reads(self, r, n):
        import screen_runtime
        orig, screen_runtime.time.sleep = screen_runtime.time.sleep, lambda x: None
        out = []
        try:
            for k in range(n):
                try:
                    out.append(r.request('https://www.youtube.com/watch?v=t', k * 10, k * 10 + 9, 's', 't', {}))
                except RuntimeError as exc:
                    out.append(str(exc))
        finally:
            screen_runtime.time.sleep = orig
        return out

    @staticmethod
    def ok():
        return SimpleNamespace(candidates=[SimpleNamespace(finish_reason='STOP')], text='[]', usage_metadata=None)

    def test_two_primary_503_trip_the_breaker(self):
        calls = []
        err = type('ServerError', (Exception,), {'code': 503})

        def send(**kw):
            calls.append(kw['model'])
            if kw['model'] == 'primary':
                raise err('busy')
            return self.ok()
        with tempfile.TemporaryDirectory() as d:
            r = self.reader(d, send, max_calls=6)
            self.assertEqual(self.run_reads(r, 4), ['[]'] * 4)
        # 前兩段各撞一次 primary 503，之後熔斷：直接打 fallback，不再白撞
        self.assertEqual(calls, ['primary', 'fallback', 'primary', 'fallback', 'fallback', 'fallback'])
        self.assertEqual(r.effective, 4)
        self.assertEqual(r.attempts, 6)

    def test_503_does_not_eat_effective_budget_but_attempts_cap_holds(self):
        err = type('ServerError', (Exception,), {'code': 503})
        state = {'n': 0}

        def send(**kw):
            state['n'] += 1
            if state['n'] % 2 == 1:
                raise err('busy')
            return self.ok()
        with tempfile.TemporaryDirectory() as d:
            r = self.reader(d, send, max_calls=3, max_attempts=100)
            self.assertEqual(self.run_reads(r, 3), ['[]'] * 3)    # 3 次 503 不算有效請求
            self.assertEqual((r.effective, r.attempts), (3, 6))
            self.assertIn('預算', self.run_reads(r, 1)[0])

        def always(**kw):
            raise err('busy')
        with tempfile.TemporaryDirectory() as d:
            r = self.reader(d, always, max_calls=12, max_attempts=5)
            out = self.run_reads(r, 5)
            self.assertEqual(r.attempts, 5)                      # 硬上限擋住
            self.assertEqual(r.effective, 0)
            self.assertIn('預算', out[-1])
            lines = (Path(d) / 'metrics.jsonl').read_text(encoding='utf-8').splitlines()
            self.assertEqual(len(lines), 5)                      # 每次嘗試與 503 都有紀錄

    def test_workflow_caps_match_approval(self):
        text = (ROOT / '.github' / 'workflows' / 'screen-identify.yml').read_text(encoding='utf-8')
        self.assertIn('SCREEN_MAX_REQUESTS=9 SCREEN_MAX_ATTEMPTS=10', text)


class ListBackoffAndVerifyLog1207(unittest.TestCase):
    """2026/12/07 夜：清單雙 503 退避重試一次；覆核窗原始讀數印進紀錄；股價不抄副視窗。"""

    def reader(self, d, send, max_calls=9, max_attempts=10, deadline=10000):
        r = Breaker503.reader(Breaker503(), d, send, max_calls=max_calls, max_attempts=max_attempts)
        r.deadline = time.monotonic() + deadline
        return r

    def patched(self, fn):
        import screen_runtime
        waits = []
        orig, screen_runtime.time.sleep = screen_runtime.time.sleep, lambda x: waits.append(x)
        try:
            return fn(), waits
        finally:
            screen_runtime.time.sleep = orig

    def test_double_503_waits_once_then_retries_primary(self):
        err = type('ServerError', (Exception,), {'code': 503})
        calls = []

        def send(**kw):
            calls.append(kw['model'])
            if len(calls) <= 2:
                raise err('busy')
            return Breaker503.ok()
        with tempfile.TemporaryDirectory() as d:
            r = self.reader(d, send)
            r.models = ['primary', 'fallback']
            os.environ['SCREEN_SHOWN_MODEL'] = 'primary'
            try:
                out, waits = self.patched(lambda: r.read_shown('https://www.youtube.com/watch?v=t', 0, 450, fps=1.0))
            finally:
                os.environ.pop('SCREEN_SHOWN_MODEL', None)
            self.assertEqual(out, '[]')
            self.assertEqual(calls, ['primary', 'fallback', 'primary'])
            self.assertIn(75.0, waits)
            self.assertEqual((r.effective, r.attempts), (1, 3))

    def test_backoff_only_once_and_respects_caps(self):
        err = type('ServerError', (Exception,), {'code': 503})

        def always(**kw):
            raise err('busy')
        with tempfile.TemporaryDirectory() as d:
            r = self.reader(d, always)
            with self.assertRaises(RuntimeError):
                self.patched(lambda: r.read_shown('https://www.youtube.com/watch?v=t', 0, 450, fps=1.0))
            self.assertEqual((r.attempts, r.effective), (4, 0))       # 兩次＋退避後兩次，就停
        with tempfile.TemporaryDirectory() as d:
            r = self.reader(d, always, max_attempts=3)
            with self.assertRaises(RuntimeError):
                self.patched(lambda: r.read_shown('https://www.youtube.com/watch?v=t', 0, 450, fps=1.0))
            self.assertEqual(r.attempts, 3)                          # 總嘗試上限擋住
        with tempfile.TemporaryDirectory() as d:
            r = self.reader(d, always, deadline=200)                 # 夠送第一輪，不夠再等 75 秒＋逾時
            with self.assertRaises(RuntimeError):
                self.patched(lambda: r.read_shown('https://www.youtube.com/watch?v=t', 0, 450, fps=1.0))
            self.assertEqual(r.attempts, 2)

    def test_verify_windows_print_raw_reads(self):
        import io
        import contextlib
        import screen_identify as si
        listed = json.dumps([
            {'from': '0:47:24', 'to': '0:51:30', 'raw_title': '群聯(8299) 日線圖', 'screen_name': '群聯',
             'screen_code': '8299', 'screen_price': '1825', 'scene': 'chart', 'confidence': '清楚'}], ensure_ascii=False)
        tail = json.dumps([
            {'from': '0:51:12', 'to': '0:51:30', 'raw_title': '聯發科(2454) 日線圖', 'screen_name': '聯發科',
             'screen_code': '2454', 'screen_price': '4000', 'scene': 'chart', 'confidence': '清楚', 'note': '列尾'}],
            ensure_ascii=False)

        class FakeReader:
            used = []

            def read_shown(self, url, start, end, fps=None):
                return listed if start == 2820 else '[]'

            def read_shown_verify(self, url, start, end, candidates=()):
                self.used.append('gemini-3.5-flash-lite')
                return tail
        video = SimpleNamespace(id='cdu532UMCjk', duration_sec=4105)
        prices = {'8299': {'prev': 1850, 'low': 1790, 'high': 1860, 'last': 1815},
                  '2454': {'prev': 4050, 'low': 3950, 'high': 4080, 'last': 4000}}
        names = dict(CODES_1207, **{'8299': '群聯'})
        buf = io.StringIO()
        os.environ['SCREEN_SHOWN_CHUNK'] = '450'
        try:
            with contextlib.redirect_stdout(buf):
                res, errors = si.read_timeline_video(FakeReader(), video, [(2820, 3270)], names, market_prices=prices,
                                                     day='2026/12/02')
        finally:
            os.environ.pop('SCREEN_SHOWN_CHUNK', None)
        log = buf.getvalue()
        self.assertIn('高解析度覆核 0:51:12–0:51:31（列尾） 模型 gemini-3.5-flash-lite：1 筆', log)
        self.assertIn('0:51:12–0:51:30 2454 聯發科 價=4000.0 清楚 chart 標題=聯發科(2454) 日線圖', log)
        self.assertEqual([(r['code'], r['confidence']) for r in res], [('8299', '清楚'), ('2454', '清楚')])

    def test_prompts_forbid_side_window_numbers(self):
        for text in (s.SHOWN_SYSTEM, s.shown_prompt(2820, 3270), s.shown_verify_prompt(3072, 3091)):
            self.assertIn('不可抄畫面旁邊其他子視窗', text)
            self.assertIn('VIX', text)


class MarketRefs(unittest.TestCase):
    def test_band_inside_is_zero_and_outside_uses_nearest(self):
        self.assertEqual(s.price_matches(1100, REFS_1207['2308']), (True, 0.0))
        ok, diff = s.price_matches(1190, REFS_1207['2308'])      # 高 1165 再 +2.1% → 仍在 ±3% 內
        self.assertTrue(ok)
        self.assertAlmostEqual(diff, round(25 / 1165, 4))
        ok, diff = s.price_matches(1300, REFS_1207['2308'])      # 舊規則（±12% 對前收）會過，新規則擋
        self.assertFalse(ok)
        self.assertAlmostEqual(diff, round(135 / 1165, 4))
        ok, diff = s.price_matches(1040, REFS_1207['2308'])      # 低 1080 再 −3.7% → 擋
        self.assertFalse(ok)
        self.assertEqual(s.price_matches(1300, {'prev': 1200}), (True, round(100 / 1200, 4)))
        self.assertEqual(s.price_matches(1300, 1200), (True, round(100 / 1200, 4)))
        self.assertEqual(s.price_matches(None, REFS_1207['2308']), (None, None))
        self.assertEqual(s.price_matches(1080, None), (None, None))

    def test_day_refs_uses_today_bar_or_intraday_quote(self):
        import screen_identify as si
        item = {'bars': [{'date': '2026/12/04', 'close': 1200}, {'date': '2026/12/07', 'low': 1080, 'high': 1165, 'close': 1080}]}
        self.assertEqual(si.day_refs(item, '2026/12/07'), {'prev': 1200, 'low': 1080, 'high': 1165, 'last': 1080})
        intraday = {'bars': [{'date': '2026/12/04', 'close': 1200}], 'quote': {'date': '2026/12/07', 'last': 1100, 'low': 1090, 'high': 1165}}
        self.assertEqual(si.day_refs(intraday, '2026/12/07'), {'prev': 1200, 'low': 1090, 'high': 1165, 'last': 1100})
        stale = {'bars': [], 'quote': {'date': '2026/12/04', 'last': 1200}}
        self.assertIsNone(si.day_refs(stale, '2026/12/07'))


class TimelineSwitch(unittest.TestCase):
    def test_timeline_requires_dry_run(self):
        import subprocess
        out = subprocess.run([sys.executable, str(HERE / 'screen_identify.py'), '--date', '2026/12/07', '--timeline'],
                             capture_output=True, text=True, encoding='utf-8', env=dict(os.environ, PYTHONIOENCODING='utf-8'))
        self.assertNotEqual(out.returncode, 0)
        self.assertIn('--dry-run', out.stderr + out.stdout)

    def test_workflow_parses_timeline_and_resolution(self):
        text = (ROOT / '.github' / 'workflows' / 'screen-identify.yml').read_text(encoding='utf-8')
        self.assertIn('--timeline', text)
        self.assertIn('SCREEN_SHOWN_RESOLUTION', text)

    def test_list_reads_default_to_35_flash_lite(self):
        import screen_runtime as rt
        os.environ.pop('SCREEN_SHOWN_MODEL', None)
        self.assertEqual(rt.shown_model(), 'gemini-3.5-flash-lite')


if __name__ == '__main__':
    unittest.main(verbosity=2)
