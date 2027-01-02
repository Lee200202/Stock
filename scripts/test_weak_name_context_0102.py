"""2027/01/02：12/31 重播，築間、瑞鼎的問卷都判對，卻因「沒有股名語境」被擋在不公開。

只補兩種講法：名稱單獨一句、下一句就叫它「這一隻股票」；把另一家公司的名字更正成這一家。
115 天原稿回測：新增命中只有 12/31 這兩檔。
"""
import contextlib
import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline'))
os.environ.setdefault('SPREADSHEET_ID', 'offline')
os.environ.setdefault('GEMINI_API_KEY', 'offline')
with contextlib.redirect_stdout(io.StringIO()):
    import pipeline as p  # noqa: E402

CODES = {'7723': '築間', '3592': '瑞鼎', '5289': '宜鼎', '5347': '世界', '9921': '巨大', '2327': '國巨*'}


class WeakNameContextTest(unittest.TestCase):
    def ok(self, name, code, text):
        with mock.patch.object(p, '_CODE_MAP', CODES):
            return p._weak_name_explicitly_stock(name, code, text)

    def test_next_sentence_calls_it_a_stock(self):
        self.assertTrue(self.ok('築間', '7723', '你們是不是吃過這一間火鍋店？築間。對不對？你知道這一隻股票多慘嗎？完了。'))

    def test_correcting_another_company_name(self):
        self.assertTrue(self.ok('瑞鼎', '3592', '好，來，再給你看。宜鼎，瑞鼎，不是宜鼎，瑞鼎，來。來，看清楚。看在幹嘛？'))

    def test_ordinary_words_still_refused(self):
        for name, code, text in (
                ('世界', '5347', '你跑遍全世界。對不對？你知道這一隻股票多慘嗎？'),
                ('世界', '5347', '世界，不是台灣，世界，大家都在看。'),
                ('巨大', '9921', '這個影響很巨大。你知道這一隻股票多慘嗎？'),
                ('築間', '7723', '我們去築間。吃完我再跟你講這一隻股票。'),
                ('築間', '7723', '築間。好吃。')):
            with self.subTest(text=text):
                self.assertFalse(self.ok(name, code, text))


if __name__ == '__main__':
    unittest.main()
