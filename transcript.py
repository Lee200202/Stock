#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
transcript.py —— 每日逐字稿抓取（自動 + 手動，手動優先）

用 Gemini API 直接讀公開的 YouTube 網址，由模型自己「聽」聲音聽打。

    這個頻道的影片**沒有任何字幕**，連 YouTube 自動產生的都沒有。
    所以任何靠抓字幕的工具都取不到逐字稿，只能讓模型聽。

不需要字幕、不需要下載影片、不需要瀏覽器，也**沒有任何會過期的憑證**——
金鑰是 API key，不會過期。

目標頻道
    https://www.youtube.com/@xinchenginsta/streams
    頻道 ID　UCPqyYS3n6yyXL2jygauXpzg
    標題　　2026/09/17(四)張震  股市盤中家教班（日期以標題為準）
    直播　　平日約 10:00 開播，11:01～11:19 結束，每集 57～70 分鐘
    回放　　直播結束後約 3～5 分鐘才處理好，那之後 Gemini 才讀得到
    保留　　頻道只留最近 5～6 部，舊的會被刪掉，所以一定要每天抓

兩套機制，手動永遠贏
    自動　排程時間到，找當天那一集，確認回放好了，用 Gemini 聽打，寫進試算表。
    手動　人直接把逐字稿貼進去（本程式 manual 子指令、後台投稿、或直接編輯試算表）。

    「影片清單」的「逐字稿來源」欄記錄那一列是誰寫的。只要是「手動」或
    「手動保留」，自動化立刻停手，不覆蓋、不重抓。

排程（台灣時間，平日）
    11:05 起每 3 分鐘敲一次；12:30 後無影片降頻，12:00 確認無當日節目即停止；已開播或查詢異常仍保留續跑。
    直播 11:19 前後結束、回放再等 3～5 分鐘，所以通常 11:25～11:40 就抓得到。

退出碼
    0  有進展或沒事做（寫入成功、已有稿、手動優先停手、回放還沒好）
    1  真的失敗（設定缺漏、試算表寫不進去、Gemini 一直失敗）
    2  Gemini 額度用完。等額度重置（太平洋時間午夜）或補一把金鑰。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import sys
import time
from pathlib import Path
import xml.etree.ElementTree as ET
import importlib.util as _completion_ilu
_completion_spec = _completion_ilu.spec_from_file_location('transcript_completion', Path(__file__).resolve().parent / 'pipeline/work_completion.py')
work_completion = _completion_ilu.module_from_spec(_completion_spec)
_completion_spec.loader.exec_module(work_completion)
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

import gspread
import requests
from google.oauth2.service_account import Credentials

from pipeline.market_holidays import is_trading_day, why_closed
from pipeline import main_volumes  # 2026/11/25 主資料分卷
from pipeline import show_leave, video_rows  # 2026/12/15 多天請假預告、同影片空白等待列

# ---------------------------------------------------------------- #
# 設定
# ---------------------------------------------------------------- #
TAIPEI = timezone(timedelta(hours=8))

DEFAULT_CHANNEL_ID = "UCPqyYS3n6yyXL2jygauXpzg"
CHANNEL_ID = os.environ.get("YOUTUBE_CHANNEL_ID", "").strip() or DEFAULT_CHANNEL_ID

TITLE_KEYWORDS = [k.strip() for k in os.environ.get(
    "TITLE_KEYWORDS", "盤中家教班").split(",") if k.strip()]

YOUTUBE_API_KEY = os.environ.get("YOUTUBE_API_KEY", "").strip()
SPREADSHEET_ID = os.environ.get("SPREADSHEET_ID", "").strip()

VIDEO_SHEET = "影片清單"
STATUS_SHEET = "系統狀態"

COL_ID, COL_DATE, COL_TITLE = "影片ID", "發布日期", "標題"
COL_STATUS, COL_REASON = "處理狀態", "失敗原因"
COL_RAW, COL_POLISHED = "原始逐字稿內容", "修飾後逐字稿內容"
COL_UPDATED, COL_SHA, COL_ALIAS = "原文更新時間", "原文SHA256", "來源別名"
COL_SOURCE = "逐字稿來源"
FULL_HEADER = [COL_ID, COL_DATE, COL_TITLE, COL_STATUS, COL_REASON,
               COL_RAW, COL_POLISHED, COL_UPDATED, COL_SHA, COL_ALIAS, COL_SOURCE]

SRC_MANUAL = "手動"
SRC_HOLD = "手動保留"
SRC_AUTO = "自動"

# 排程。實測最近幾集「進入頻道清單」的時間：
#   9/14 11:15　9/15 11:07　9/16 11:04　9/17 11:24　9/18 11:18
# 影片是在直播「結束時」才進清單，不是開播時，所以範圍落在 11:04～11:24。
# 起點設 11:05 才接得住早收的那幾天；設 11:20 的話，9/15、9/16 那種日子
# 明明 11:07 就抓得到，卻要白等十幾分鐘。
#
# 提早的代價幾乎是零：影片還沒出現時只用 YouTube API 問一句（約 2 units），
# 不呼叫 Gemini。撞到直播中也只會回報「直播中」然後等下一輪。
POLL_START = os.environ.get("POLL_START", "11:05").strip()
POLL_UNTIL = os.environ.get("POLL_UNTIL", "15:30").strip()
POLL_INTERVAL = int(os.environ.get("POLL_INTERVAL_SEC", "180"))
IDLE_POLL_INTERVAL = int(os.environ.get("IDLE_POLL_INTERVAL_SEC", "600"))
SLOW_POLL_AFTER = os.environ.get("SLOW_POLL_AFTER", "12:30").strip()
TIME_BUDGET = int(os.environ.get("TIME_BUDGET_SEC", "1500"))
# 他請假、臨時停播的日子（2026/09/24 就是：開盤，但他前一天在節目裡說「明天我放假」）。
# 休市日由 why_closed 擋掉，這一個擋的是「有開盤、沒有節目」。
#
# 為什麼不是 11:05 就判定：那時候他可能只是還沒開台。頻道上完全沒有今天的影片
# ——不是排定中、不是直播中、也不是已結束——要到節目照理已經播完才算數。
# 管理者指定中午 12:00 截止；無當日影片就停止該日，下一交易日自動恢復。
# 已偵測到直播／預告仍等回放；API 失敗不能當成查無影片。
NO_SHOW_AFTER = os.environ.get("NO_SHOW_AFTER", "12:00").strip()
NO_SHOW_KIND = "今日無直播"
PLANNED_NO_SHOW_KIND = "預告停播"

# 直播結束後要等幾分鐘才送給 Gemini。YouTube 要先把回放處理好，
# 太早送過去會拿到「影片無法存取」或半截內容。
READY_DELAY_MIN = int(os.environ.get("READY_DELAY_MINUTES", "5"))

# Gemini模型呼叫
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "").strip() or "gemini-3.5-flash-lite"

# 備援模型。可以填多個，逗號分隔，會依序往下試。填 none／off／- 表示不要備援。
#
# **預設留空，刻意的。** 這裡不替你填一個沒驗證過的模型名稱：
# 模型不存在時 API 回 404，而 404 在本程式是不重試的硬失敗，
# 等於把「多一條退路」變成「多一個必定失敗的步驟」。
#
# 但有備援是有意義的，值得你花五分鐘設好。2026/09/17 的教訓：
# 主模型回 high demand 時，程式在兩把金鑰之間輪流重送，四次全敗、
# 耗掉 11 分鐘、整集失敗。壅塞的是模型本身，所有金鑰共用同一份容量，
# 換金鑰不可能有用——要換的是模型。額度也是每個模型分開算的，
# 所以備援模型對「額度用完」同樣有效。
#
# 你的金鑰實際能用哪些模型，跑 `python transcript.py check` 會列出來，
# 從那份清單挑一個填進 GEMINI_FALLBACK_MODEL 就好。
#
# 沒設也不會整集失敗：所有模型都忙時會判成「還沒好」，交給輪詢迴圈
# 三分鐘後重試，已完成的片段也會保留（見 Transcriber.transcribe 的 cache）。
_fb = os.environ.get("GEMINI_FALLBACK_MODEL", "").strip()
if _fb.lower() in ("none", "off", "false", "0", "-"):
    GEMINI_FALLBACK_MODELS = []
else:
    GEMINI_FALLBACK_MODELS = [m.strip() for m in _fb.split(",") if m.strip()]
GEMINI_FALLBACK_MODEL = GEMINI_FALLBACK_MODELS[0] if GEMINI_FALLBACK_MODELS else ""
# 2026/10/05 全片實抓：15 分鐘補回 30 分鐘漏掉的跨段條件，且耗時較短。
# 仍循序取稿，避免同時送多段加重限流；環境變數可回退或另做比較。
SEGMENT_MINUTES = int(os.environ.get("SEGMENT_MINUTES", "15"))
# 0 = 不指定 fps（API 預設每秒一張畫面）。實測 fps=0.2 雖然省 token，
# 但部分片段會一直回 400，所以預設不帶。
VIDEO_FPS = float(os.environ.get("VIDEO_FPS", "0"))

VOCABULARY = os.environ.get("VOCABULARY", "").strip() or (
    "張震,信誠環球投顧,加權指數,櫃買指數,台積電,聯發科,鴻海,外資,投信,自營商,"
    "三大法人,融資,融券,當沖,月線,季線,半年線,年線,K線,KD,MACD,RSI,布林通道,"
    "多頭,空頭,停損,停利,除權息,法說會,費半,那斯達克,道瓊,聯準會,CPI,ETF")

# 當天會員簡訊與近期紀錄裡的股名。固定詞表只有三檔權值股，講者當天買賣的那一檔不在裡面時，
# 模型只能照音寫：2026/10/05 的勤誠被寫成「行神、情神、程成、情晨」四種，後段因此對不到代號。
_DAY_VOCAB = []
DAY_VOCAB_DAYS = 14
DAY_VOCAB_LIMIT = 40


# 2026/11/12：直播畫面辨識學到的詞（複核紀錄「詞庫學習」已採用的列，見 scripts/daily_review/vocab_learn.py）。
# 新股名當專有名詞；聽錯過的音另外提示「易聽錯」，讓模型照畫面上的正確股名寫。
_LEARNED = []
_MISHEARD = []
LEARNED_LIMIT = 40


def vocabulary() -> str:
    words = _DAY_VOCAB + [n for n in _LEARNED if n not in _DAY_VOCAB]
    text = VOCABULARY + ("," + ",".join(words) if words else "")
    if _MISHEARD:
        # 2026/11/12 外部 AI 建議：只當辨音參考，不能把另一家真公司硬寫成詞表上的股名。
        text += ("（以下只供辨音參考，不代表這次一定如此；先忠實寫下聽到的音，若明顯就是右邊的股名才寫右邊；"
                 "聽到的是另一家真公司就照那家寫：" + "、".join(f"{h}→{n}" for h, n in _MISHEARD) + "）")
    return text


def load_learned_vocabulary():
    """讀畫面辨識學到的詞；沒有 REVIEW_LOG_ID 或讀不到就不加（聽打照常）。"""
    sys.path.insert(0, str(Path(__file__).resolve().parent / "scripts" / "daily_review"))
    try:
        import vocab_learn
        names, pairs = vocab_learn.load_adopted()
    except Exception as e:                                   # noqa: BLE001
        log(f"（讀不到畫面辨識學到的詞：{type(e).__name__}）")
        return [], []
    known = set(VOCABULARY.split(","))
    _LEARNED[:] = [n for n in names if n not in known][:LEARNED_LIMIT]
    _MISHEARD[:] = pairs[:LEARNED_LIMIT]
    return list(_LEARNED), list(_MISHEARD)


def load_day_vocabulary(ss, date_str) -> list:
    """從「操作紀錄」「會員持股」取最近兩週（含當天）的股名，新的排前面。讀不到就維持固定詞表。"""
    try:
        target = datetime.strptime(date_str, "%Y/%m/%d").date()
    except ValueError:
        return []
    found = []
    for sheet in ("操作紀錄", "會員持股"):
        try:
            rows = sheets_retry(ss.worksheet(sheet).get_all_records)
        except Exception as e:
            log(f"（讀不到「{sheet}」，聽打詞表不加當天股名：{type(e).__name__}）")
            continue
        for r in rows:
            try:
                day = datetime.strptime(norm_date(r.get("日期")), "%Y/%m/%d").date()
            except ValueError:
                continue
            name = re.sub(r"[*＊\s]", "", str(r.get("股票名稱") or ""))
            if 0 <= (target - day).days <= DAY_VOCAB_DAYS and 2 <= len(name) <= 8:
                found.append((day, name))
    names = []
    for _, name in sorted(found, key=lambda x: x[0], reverse=True):
        if name not in names and name not in VOCABULARY.split(","):
            names.append(name)
    _DAY_VOCAB[:] = names[:DAY_VOCAB_LIMIT]
    return list(_DAY_VOCAB)


SYSTEM_INSTRUCTION = """你是專業的中文逐字稿聽打員，負責把台灣股市直播節目「張震 股市盤中家教班」的語音完整轉成文字。

規則：
1. 逐字完整聽打，不可摘要、省略、改寫或自行補充；「嗯」「那個」等無意義口頭禪可略過，但所有觀點、數字、個股、價位都必須保留。
2. 使用繁體中文與台灣用語，標點符號用全形。
3. 股票代號、指數點位、價格、漲跌幅、日期一律用阿拉伯數字（例如：2330 台積電、跌破 22,500 點、漲 3.5%）。
4. 依語意或話題轉換分段，段落之間空一行。
5. 主持人唸出的觀眾留言照實聽打。
6. 片頭等待畫面、背景音樂、無人說話的片段直接略過，不要描述。
7. 股名優先依實際語音、畫面與提供的專有名詞詞表核對正確寫法；詞表不是當天提及清單，不能因此補出未說的股票。聽不清楚的股名或數字寫成［聽不清楚］，不得猜測。
8. 只輸出逐字稿本文，不要加標題、前言、摘要、結語或聽打請求文字；不得跨出指定的起訖時間。主持人確實重複的話保留，不得自行生成重複段落。"""

MIN_TRANSCRIPT = int(os.environ.get("MIN_TRANSCRIPT", "200"))
SHORT_HINT = 5000
SHEET_CELL_LIMIT = 49000

RUN_STARTED = time.monotonic()
TRANSIENT = (429, 500, 502, 503, 504)

# Windows 主控台預設 cp950，中文訊息會變亂碼，那些訊息要看得懂才有用。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass


class NotReadyYet(Exception):
    """回放還沒好。不是錯誤，是還沒輪到。"""


class QuotaExhausted(Exception):
    """Gemini 額度用完。等重置或補金鑰，重試沒有用。"""


class ModelOverloaded(Exception):
    """暫時過載；有限輪替與退避後，使用備援或交下一輪重試。"""


class BackgroundUnavailable(Exception):
    """背景工作送得出去、卻查不回結果；改用串流重送同一段。"""


class AuthenticationConflict(RuntimeError):
    """兩條通道仍有相同認證衝突；保留片段並報錯，不輪換金鑰空轉。"""


class Done(Exception):
    """這一天已經處理完，不必再敲。"""

    def __init__(self, reason: str, code: int = 0):
        super().__init__(reason)
        self.reason = reason
        self.code = code


class SegmentCache(dict):
    """每完成一段就原子存檔，GitHub 下一個 job 可接續；未完成段不當原稿。"""
    def __init__(self, path):
        super().__init__()
        self.path = path
        if path.exists():
            try:
                for item in json.loads(path.read_text(encoding='utf-8')):
                    start, end, text = item
                    if isinstance(start,int) and isinstance(end,int) and end>start and isinstance(text,str) and text.strip():
                        dict.__setitem__(self,(start,end),text)
            except (ValueError, TypeError, OSError):
                self.clear()

    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix('.tmp')
        temp.write_text(json.dumps([[a,b,t] for (a,b),t in self.items()],ensure_ascii=False),encoding='utf-8')
        temp.replace(self.path)


def segment_cache_for(video):
    folder = os.environ.get('TRANSCRIPT_CACHE_DIR','').strip()
    if not folder:
        return _SEGMENT_CACHE.setdefault(video.id,{})
    identity = json.dumps([video.id,video.duration_sec,SEGMENT_MINUTES,SYSTEM_INSTRUCTION,vocabulary()],ensure_ascii=False)
    return SegmentCache(Path(folder)/ (hashlib.sha256(identity.encode()).hexdigest()+'.json'))


def log(msg: str = ""):
    """所有輸出都帶台北時間。GitHub 與 Cloud 的時間戳是 UTC，差八小時，
    不標清楚對照日誌會一直算錯。"""
    if not msg:
        print(flush=True)
        return
    print(f"[{datetime.now(TAIPEI):%H:%M:%S}] {msg}", flush=True)


def hms(seconds) -> str:
    h, rem = divmod(int(seconds), 3600)
    m, s = divmod(rem, 60)
    return f"{h:d}:{m:02d}:{s:02d}"


def parse_hhmm(s: str):
    m = re.match(r"^(\d{1,2}):(\d{2})$", (s or "").strip())
    if not m:
        raise ValueError(f"時間格式必須是 HH:MM，收到「{s}」")
    return int(m.group(1)), int(m.group(2))


def at_taipei(d: date, hhmm: str) -> datetime:
    h, m = parse_hhmm(hhmm)
    return datetime(d.year, d.month, d.day, h, m, tzinfo=TAIPEI)


def norm_date(v) -> str:
    """把試算表各種日期寫法統一成 yyyy/MM/dd。"""
    if isinstance(v, datetime):
        return (v.astimezone(TAIPEI) if v.tzinfo else v).strftime("%Y/%m/%d")
    if isinstance(v, date):
        return v.strftime("%Y/%m/%d")
    s = str(v or "").strip().replace("-", "/")
    m = re.match(r"(\d{4})/(\d{1,2})/(\d{1,2})", s)
    if m:
        return f"{m.group(1)}/{int(m.group(2)):02d}/{int(m.group(3)):02d}"
    eng = re.search(r"\b(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+"
                    r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+"
                    r"(\d{1,2})\s+(20\d{2})\b", s, re.I)
    if eng:
        months = {n.lower(): i for i, n in enumerate(
            ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep",
             "Oct", "Nov", "Dec"), 1)}
        return f"{eng.group(3)}/{months[eng.group(1).lower()]:02d}/{int(eng.group(2)):02d}"
    return ""


def sha256(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def cell(text: str) -> str:
    text = text or ""
    if len(text) > SHEET_CELL_LIMIT:
        log(f"警告：內容 {len(text)} 字超過試算表單格上限，已截斷")
        return text[:SHEET_CELL_LIMIT] + "\n\n（超過試算表單格上限，已截斷）"
    return text


def gemini_keys() -> list:
    """收集所有可用的 Gemini 金鑰。

    額度是「每把金鑰、每個模型分開算」的，多備幾把就能在免費額度內
    處理完一整集。支援三種寫法，可混用：
        GEMINI_API_KEY=key1
        GEMINI_API_KEY=key1,key2,key3
        GEMINI_API_KEY_2=key2　GEMINI_API_KEY_3=key3　…
    """
    keys = []
    for part in os.environ.get("GEMINI_API_KEY", "").split(","):
        part = part.strip()
        if part:
            keys.append(part)
    for name, value in sorted(os.environ.items()):
        if re.fullmatch(r"GEMINI_API_KEY_\d+", name):
            v = value.strip()
            if v and v not in keys:
                keys.append(v)
    return keys


# ---------------------------------------------------------------- #
# 試算表
# ---------------------------------------------------------------- #
def sheets_retry(fn, *args, **kwargs):
    """Google Sheets 偶發 429 / 5xx。429 是每分鐘配額，退避要跨過整個
    一分鐘窗口才有意義，所以最長等到 70 秒，並加抖動避免重試又一起撞上去。"""
    last = None
    relief = 0
    delays = (0, 10, 30, 70)
    i = 0
    while i < len(delays):
        if delays[i]:
            time.sleep(delays[i] + random.uniform(0, 3))
        call = main_volumes.rebind(fn)   # 2026/11/25 換卷後綁在舊卷的呼叫改到新卷同名分頁
        try:
            return call(*args, **kwargs)
        except gspread.exceptions.APIError as e:
            # 2026/11/25：主表「檔案太大、無法繼續編輯」→ 請 Apps Script 先清空白欄、不夠就整本換新，立刻重試
            if relief < 2 and main_volumes.is_too_large(e) and main_volumes.relieve(str(e), main_volumes.id_of(call)):
                relief += 1
                continue
            code = getattr(getattr(e, "response", None), "status_code", None)
            if code not in TRANSIENT:
                raise
            last = code
            log(f"Sheets 回傳 {code}，第 {i + 1} 次重試")
            i += 1
    raise RuntimeError(f"Google Sheets 連續重試失敗，最後狀態 {last}")


SHEETS_SCOPES = ["https://www.googleapis.com/auth/spreadsheets",
                 "https://www.googleapis.com/auth/drive.file"]


def _sheets_credentials():
    """取得寫試算表用的憑證，並回報用的是哪一種身分。

    服務帳號 JSON 金鑰不會過期，ADC 也不會。這支程式已經沒有任何
    「會自己失效」的憑證了。
    """
    raw = os.environ.get("GOOGLE_SHEETS_SERVICE_ACCOUNT", "").strip() \
        or os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if raw:
        # 有些部署方式會把 JSON 轉成 base64 再存進 Secret，兩種都收。
        if not raw.lstrip().startswith("{"):
            import base64
            try:
                raw = base64.b64decode(raw).decode("utf-8")
            except Exception as e:
                raise SystemExit(f"服務帳號內容既不是 JSON 也不是合法 base64：{e}")
        try:
            info = json.loads(raw)
        except Exception as e:
            raise SystemExit(f"服務帳號 JSON 解析失敗：{e}")
        return (Credentials.from_service_account_info(info, scopes=SHEETS_SCOPES),
                info.get("client_email", "（讀不到）"))

    try:
        import google.auth
        creds, _ = google.auth.default(scopes=SHEETS_SCOPES)
    except Exception as e:
        raise SystemExit(
            "找不到可用的 Google 憑證。二選一：\n"
            "  1. 設 GOOGLE_SHEETS_SERVICE_ACCOUNT（服務帳號 JSON 整份內容，或其 base64）\n"
            "  2. 跑在有 ADC 的環境（Cloud Run／GCE）\n"
            f"原始訊息：{e}")
    return creds, getattr(creds, "service_account_email", "") or "（ADC 身分）"


def open_sheets():
    if not SPREADSHEET_ID:
        raise SystemExit("缺少 SPREADSHEET_ID。就是試算表網址中 /d/ 與 /edit 之間那一長串。")
    creds, who = _sheets_credentials()
    gc = gspread.authorize(creds)
    main_volumes.remember(gc, who)
    def _blocked(code, extra=""):
        return SystemExit(
            f"開不了試算表（HTTP {code}）。\n"
            f"\n"
            f"  要分享給這個信箱（權限給「編輯者」）：\n"
            f"      {who}\n"
            f"\n"
            f"  試算表 →「共用」→ 貼上上面那個信箱 → 權限選「編輯者」\n"
            f"  →「通知使用者」取消勾選 →「共用」。\n"
            f"\n"
            f"  另一個可能：專案沒有啟用 Google Sheets API 與 Google Drive API。\n"
            + (f"\n原始訊息：{extra[:300]}" if extra else ""))

    # gspread 6 會把 HTTP 錯誤換成別的型別再丟出來，不是原本的 APIError：
    #   403 → 內建的 PermissionError（而且訊息是空的）
    # 404對應SpreadsheetNotFound，表示找不到試算表。
    # 只接 APIError 的話這兩種最常見的狀況都會漏掉，使用者看到的是一長串
    # traceback 加一行 PermissionError，完全看不出「要去分享試算表給誰」。
    try:
        # 2026/11/25 分卷：向 Apps Script 查目前使用中的一卷（查不到就是 SPREADSHEET_ID）
        return sheets_retry(gc.open_by_key, main_volumes.active_id(SPREADSHEET_ID, who))
    except PermissionError as e:
        raise _blocked(403, str(e))
    except gspread.exceptions.SpreadsheetNotFound as e:
        raise SystemExit(
            f"找不到這張試算表（HTTP 404）。SPREADSHEET_ID 可能貼錯了。\n"
            f"  ID 是網址中 /d/ 與 /edit 之間那一長串。\n"
            f"原始訊息：{str(e)[:200]}")
    except gspread.exceptions.APIError as e:
        code = getattr(getattr(e, "response", None), "status_code", None)
        if code in (403, 404):
            raise _blocked(code, str(e))
        raise


def video_sheet(ss):
    """取得「影片清單」，順便補齊表頭缺掉的欄位。

    只補「尾巴少掉的那幾欄」；中間對不上時不動，那種情況要人看過，
    自動補只會把整排欄位錯開，比缺一欄糟得多。
    """
    try:
        ws = ss.worksheet(VIDEO_SHEET)
    except gspread.WorksheetNotFound:
        ws = sheets_retry(ss.add_worksheet, title=VIDEO_SHEET,
                          rows=2000, cols=len(FULL_HEADER))
        sheets_retry(ws.update, range_name="A1", values=[FULL_HEADER])
        log(f"已建立「{VIDEO_SHEET}」分頁")
        return ws, list(FULL_HEADER)

    header = [str(h).strip() for h in sheets_retry(ws.row_values, 1)]
    for i, have in enumerate(header[:7]):
        if have != FULL_HEADER[i]:
            log(f"注意：「{VIDEO_SHEET}」第 {i + 1} 欄是「{have}」，"
                f"與預期的「{FULL_HEADER[i]}」不同，不自動補欄，請人工確認表頭。")
            return ws, header
    # 排版欄可能早於來源欄加入，不能用總欄數猜「已補齊」。既有欄位一律不搬動。
    add = [h for h in FULL_HEADER if h not in header]
    if not add:
        return ws, header
    if ws.col_count < len(header) + len(add):
        sheets_retry(ws.add_cols, len(header) + len(add) - ws.col_count)
    sheets_retry(ws.update,
                 range_name=gspread.utils.rowcol_to_a1(1, len(header) + 1),
                 values=[add])
    log(f"「{VIDEO_SHEET}」補上欄位：{'、'.join(add)}")
    return ws, header + add


def col_a1(header, name, row):
    if name not in header:
        return None
    return gspread.utils.rowcol_to_a1(row, header.index(name) + 1)


def pick_row(rows, video_id, date_str):
    """挑出代表當天的那一列。

    ID 優先；同 ID／同日有多列時，以原文更新時間、原文長度、列號決定，
    不能直接拿第一筆——重複投稿時第一筆往往是最舊的那份。
    """
    cands = [(i, r) for i, r in enumerate(rows, 2)
             if (video_id and str(r.get(COL_ID) or "").strip() == video_id)
             or norm_date(r.get(COL_DATE)) == date_str]
    if not cands:
        return None, None

    def rank(pair):
        i, r = pair
        return (source_of(r) in (SRC_MANUAL, SRC_HOLD),
                bool(video_id and str(r.get(COL_ID) or "").strip() == video_id),
                str(r.get(COL_UPDATED) or ""),
                len(str(r.get(COL_RAW) or "")), i)
    return max(cands, key=rank)


def read_state(ss, video_id, date_str):
    ws, header = video_sheet(ss)
    rows = sheets_retry(ws.get_all_records)
    idx, row = pick_row(rows, video_id, date_str)
    return ws, header, idx, (row or {})


def source_of(row) -> str:
    """那一列的逐字稿是誰寫的。

    「逐字稿來源」欄空白但已有原文的舊資料，一律當成手動——那一欄是後來
    才加的，在它之前所有原文都是人貼的，當成自動就等於允許機器覆蓋人工
    成果，那是這支程式唯一真正不可逆的傷害。
    """
    src = str(row.get(COL_SOURCE) or "").strip()
    if src:
        return src
    return SRC_MANUAL if str(row.get(COL_RAW) or "").strip() else ""


def write_status_log(ss, kind: str, detail: str = ""):
    """每一輪往「系統狀態」寫一列。寫入失敗不可以影響主流程。"""
    try:
        try:
            ws = ss.worksheet(STATUS_SHEET)
        except Exception:
            ws = sheets_retry(ss.add_worksheet, title=STATUS_SHEET, rows=2000, cols=6)
            sheets_retry(ws.append_row, ["時間", "類別", "說明", "模式", "執行環境"])
        where = "GitHub Actions" if os.environ.get("GITHUB_ACTIONS") else "本機"
        sheets_retry(ws.append_row, [
            datetime.now(TAIPEI).strftime("%Y/%m/%d %H:%M:%S"),
            kind, str(detail)[:800], "逐字稿抓取", where])
    except Exception as e:
        log(f"（系統狀態寫入失敗，不影響本次結果：{e}）")


def save_transcript(ss, video, date_str, text, source, note="", extends=False):
    """把日期與逐字稿寫進「影片清單」。同一天已經有列就更新，沒有就新增。
    video["aliases"]：多支影片時全部的影片 ID，寫進「來源別名」。
    extends：既有自動原稿少了後來出現的影片，這次是補齊的完整稿（仍只追加新列，不覆寫）。"""
    ws, header, idx, row = read_state(ss, video.get("id", ""), date_str)
    if any(h not in header for h in FULL_HEADER):
        raise RuntimeError('影片清單缺必要欄位，尚未寫入；請核對表頭')
    if source == SRC_AUTO:
        if source_of(row) in (SRC_MANUAL, SRC_HOLD):
            raise Done('聽打期間收到手動投稿／保留，保留人工內容，自動結果不覆蓋。')
        if len(str(row.get(COL_RAW) or '').strip()) >= MIN_TRANSCRIPT and not (
                extends and set(video.get("aliases") or ()) - covered_ids(row)):
            raise Done('聽打期間已有完整原稿，本次不重複寫入。')
        # Sheets API 沒有與 GAS 共用的 compare-and-swap。自動結果只追加，
        # 即使人工在這次讀取後才貼稿，也不會覆寫它。三端選列均手動優先。
        idx = None
    now = datetime.now(TAIPEI).strftime("%Y/%m/%d %H:%M:%S")
    body = cell(text)
    values = {
        COL_ID: video.get("id", "") or str(row.get(COL_ID) or ""),
        COL_DATE: date_str,
        COL_TITLE: video.get("title", "") or str(row.get(COL_TITLE) or ""),
        COL_STATUS: "逐字稿已就緒",
        COL_REASON: note,
        COL_RAW: body,
        COL_UPDATED: now,
        COL_SHA: sha256(body),
        COL_SOURCE: source,
        COL_ALIAS: ",".join(video.get("aliases") or ()),
        COL_POLISHED: '',
        '排版稿JSON': '', '排版稿指紋': '', '排版稿方式': '',
    }

    if idx is None:
        sheets_retry(ws.append_row, [values.get(h, "") for h in header],
                     value_input_option="RAW", table_range="A1")
        log(f"新增一列：{date_str}　{values[COL_TITLE]}")
        # 每日流程若先到，會留一列「等待中」的空白列；原稿落地後就刪掉，之後每個讀取端只剩一列可讀。
        video_rows.drop_blank_duplicates(ws, date_str, sheets_retry)
    else:
        updates = []
        for name, val in values.items():
            a1 = col_a1(header, name, idx)
            if a1:
                updates.append({"range": a1, "values": [[val]]})
        sheets_retry(ws.batch_update, updates, value_input_option="RAW")
        log(f"更新第 {idx} 列：{date_str}")

    log(f"逐字稿 {len(body)} 字　SHA256={values[COL_SHA]}　來源={source}")
    if len(body) < SHORT_HINT:
        log(f"注意：只有 {len(body)} 字，對一小時的直播而言偏短，請抽查是不是完整的一份。")
    return idx


# ---------------------------------------------------------------- #
# YouTube影片來源
# ---------------------------------------------------------------- #
TITLE_DATE = re.compile(r"(20\d{2})[/\-.](\d{1,2})[/\-.](\d{1,2})")
ISO_DURATION = re.compile(r"P(?:\d+D)?T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?")


@dataclass
class Video:
    id: str
    title: str
    date: date
    url: str = ""
    duration_sec: int = 0
    live_status: str = "none"       # 影片狀態依序為直播、預告或一般回放。
    privacy: str = "public"
    ended_at: datetime = None
    detailed: bool = field(default=False)
    started_at: datetime = None      # 實際開播時間；同一天有多支影片時依它排先後

    def __post_init__(self):
        if not self.url:
            self.url = f"https://www.youtube.com/watch?v={self.id}"

    def is_ready(self, now: datetime) -> bool:
        """直播已結束、回放處理完成且公開，Gemini 才讀得到。

        四個條件缺一不可。少了 duration > 0 這一條最容易出事：直播剛結束時
        YouTube 還沒算出片長，那時送給 Gemini 會拿到半截或整個失敗。
        """
        return (self.live_status == "none"
                and self.ended_at is not None
                and now - self.ended_at >= timedelta(minutes=READY_DELAY_MIN)
                and self.privacy == "public"
                and self.duration_sec > 0)

    def status_text(self, now: datetime) -> str:
        if self.live_status == "upcoming":
            return "尚未開播"
        if self.live_status == "live":
            return "直播中"
        if self.privacy != "public":
            return f"非公開影片（{self.privacy}）"
        if not self.detailed:
            return "還沒查詳細狀態（缺 YOUTUBE_API_KEY）"
        if self.ended_at is None:
            return "尚未取得直播結束時間，等待 YouTube 狀態更新"
        if self.duration_sec == 0:
            return "直播已結束，YouTube 回放處理中"
        if not self.is_ready(now):
            waited = (now - self.ended_at).total_seconds() / 60
            return f"回放剛好，等滿 {READY_DELAY_MIN} 分鐘緩衝（已等 {waited:.0f} 分）"
        return "可轉錄"


def parse_duration(value: str) -> int:
    m = ISO_DURATION.fullmatch((value or "").strip())
    if not m:
        return 0
    h, mi, s = (int(x) if x else 0 for x in m.groups())
    return h * 3600 + mi * 60 + s


def _iso_time(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def date_from_title(title: str, fallback):
    """標題日期優先於 published。

    直播的 published 是「排程建立時間」，可能早於實際開播日；
    但標題「2026/09/17(四)張震 股市盤中家教班」一定是當天。
    """
    m = TITLE_DATE.search(title or "")
    if not m:
        return fallback
    try:
        return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)),
                        tzinfo=TAIPEI).date()
    except ValueError:
        return fallback


def is_target(title: str) -> bool:
    return any(k in (title or "") for k in TITLE_KEYWORDS)


def fetch_feed():
    """列出頻道最近的影片。有 API 金鑰就用 API，沒有才退回 RSS。

    RSS 對機房 IP 會穩定回 404，不是暫時節流、重試無效。而且 RSS 也拿不到
    片長與直播結束時間，所以沒有金鑰時只能知道「影片在不在」，
    不能判斷「回放好了沒」。
    """
    if YOUTUBE_API_KEY:
        try:
            return fetch_feed_api()
        except Exception as e:
            log(f"YouTube Data API 失敗（{e}），改用 RSS 備援")
    return fetch_feed_rss()


def _yt_get(endpoint, **params):
    params["key"] = YOUTUBE_API_KEY
    try:
        r = requests.get(f"https://www.googleapis.com/youtube/v3/{endpoint}",
                         params=params, timeout=30)
    except requests.RequestException as exc:
        # requests 的例外可能含 query 金鑰；只回報類型，不輸出完整 URL。
        raise RuntimeError(f"{endpoint} 連線失敗：{type(exc).__name__}") from None
    if r.status_code != 200:
        raise RuntimeError(f"{endpoint} HTTP {r.status_code}：{r.text[:200]}")
    return r.json()


def fetch_feed_api(limit=15):
    """uploads 播放清單 → videos 詳情。

    頻道 ID 的 UC 換成 UU 就是 uploads 播放清單。兩次呼叫共約 3 units，
    每日配額 10,000，離上限很遠。
    """
    if not CHANNEL_ID.startswith("UC"):
        raise RuntimeError(
            f"頻道 ID「{CHANNEL_ID}」不是 UC 開頭。@xinchenginsta 這種代稱"
            f"不能直接用，要填 {DEFAULT_CHANNEL_ID}。")
    data = _yt_get("playlistItems", part="contentDetails",
                   playlistId="UU" + CHANNEL_ID[2:], maxResults=limit)
    ids = [it["contentDetails"]["videoId"] for it in data.get("items", [])
           if it.get("contentDetails", {}).get("videoId")]
    if not ids:
        return []

    return fetch_video_details(ids)


def fetch_video_details(ids):
    out = []
    detail = _yt_get("videos", part="snippet,contentDetails,liveStreamingDetails,status",
                     id=",".join(ids))
    if {v.get("id") for v in detail.get("items", [])} != set(ids):
        raise NotReadyYet("影片詳情缺漏，等待 YouTube 更新，不能判定停播")
    for v in detail.get("items", []):
        sn = v.get("snippet", {})
        live = v.get("liveStreamingDetails", {}) or {}
        title = (sn.get("title") or "").strip()
        started = _iso_time(live.get("actualStartTime"))
        fallback = (started or _iso_time(live.get("scheduledStartTime"))
                    or _iso_time(sn.get("publishedAt")))
        fallback = fallback.astimezone(TAIPEI).date() if fallback else date.today()
        out.append(Video(
            id=v["id"], title=title, date=date_from_title(title, fallback),
            duration_sec=parse_duration(v.get("contentDetails", {}).get("duration", "")),
            live_status=sn.get("liveBroadcastContent", "none") or "none",
            privacy=(v.get("status", {}) or {}).get("privacyStatus", "public"),
            ended_at=_iso_time(live.get("actualEndTime")),
            detailed=True, started_at=started))
    out.sort(key=lambda x: x.date, reverse=True)
    log(f"YouTube Data API 取得 {len(out)} 支影片")
    return out


def fetch_feed_rss():
    """RSS 備援。拿得到影片與標題，拿不到片長與結束時間。"""
    url = f"https://www.youtube.com/feeds/videos.xml?channel_id={CHANNEL_ID}"
    headers = {
        "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"),
        "Accept": "application/atom+xml,application/xml,text/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-TW,zh;q=0.9",
    }
    last = ""
    for attempt, delay in enumerate((0, 4, 12, 30)):
        if delay:
            time.sleep(delay)
        try:
            r = requests.get(url, timeout=30, headers=headers)
        except Exception as e:
            last = str(e)
            continue
        if r.status_code == 200:
            root = ET.fromstring(r.text)
            ns = {"a": "http://www.w3.org/2005/Atom",
                  "yt": "http://www.youtube.com/xml/schemas/2015"}
            out = []
            for e in root.findall("a:entry", ns):
                title = (e.find("a:title", ns).text or "").strip()
                pub = _iso_time(e.find("a:published", ns).text)
                out.append(Video(id=e.find("yt:videoId", ns).text, title=title,
                                 date=date_from_title(title, pub.astimezone(TAIPEI).date())))
            out.sort(key=lambda x: x.date, reverse=True)
            log(f"RSS 取得 {len(out)} 支影片（沒有片長與結束時間）")
            return out
        last = f"HTTP {r.status_code}"
        log(f"RSS 第 {attempt + 1} 次回 {last}，重試")
    raise RuntimeError(
        f"YouTube RSS 連續失敗（最後 {last}）。設定 YOUTUBE_API_KEY 可以避開——"
        f"RSS 對機房 IP 會穩定回 404，而且拿不到判斷回放是否就緒所需的欄位。")


def order_parts(videos):
    """純函式：同一天的多支影片依實際開播時間排先後（沒有開播時間的排最後，再依影片ID固定順序）。
    2026/12/03 直播中斷重開：10:01 第 1 支（19 分鐘）、10:26 第 2 支；uploads 清單新的在前，以前只會挑到第 2 支。"""
    far = datetime.max.replace(tzinfo=TAIPEI)
    uniq = {v.id: v for v in videos}
    return sorted(uniq.values(), key=lambda v: (v.started_at or v.ended_at or far, v.id))


def find_video(target: date, require_details=False, verify_absence=False):
    """找出指定日期的第一支影片。找不到回 None——早上還沒開播時那是常態。"""
    parts = find_videos(target, require_details, verify_absence)
    return parts[0] if parts else None


def find_videos(target: date, require_details=False, verify_absence=False):
    """找出指定日期的所有影片（直播中斷重開時會有兩支以上），依開播先後排列。找不到回 []。"""
    if require_details and not YOUTUBE_API_KEY:
        raise Done("自動取稿需要 YOUTUBE_API_KEY 判斷直播與回放狀態。", code=1)
    try:
        videos = fetch_feed_api() if require_details else fetch_feed()
        found = [v for v in videos if v.date == target and is_target(v.title)]
        if found:
            return order_parts(found)
        if verify_absence:
            # uploads 可能尚未收錄直播；只在最後判定時增加搜尋，平時用低成本清單。
            ids = set()
            for event in ("live", "upcoming", "completed"):
                token = None
                pages = 0
                while True:
                    params = dict(part="snippet", channelId=CHANNEL_ID,
                                  type="video", eventType=event, maxResults=50)
                    if event == "completed":
                        params["order"] = "date"
                        # 不限定建立日：今日直播可能早已排定。涵蓋既有標題的 /、- 與零補位。
                        params["q"] = "|".join(
                            f"{target.year}{sep}{month}{sep}{day}"
                            for sep in ("/", "-")
                            for month in dict.fromkeys((str(target.month), f"{target.month:02d}"))
                            for day in dict.fromkeys((str(target.day), f"{target.day:02d}")))
                    if token:
                        params["pageToken"] = token
                    data = _yt_get("search", **params)
                    ids.update(it["id"]["videoId"] for it in data.get("items", [])
                               if it.get("id", {}).get("videoId"))
                    token = data.get("nextPageToken")
                    pages += 1
                    if not token:
                        break
                    if pages >= 3:
                        raise NotReadyYet("搜尋清單超過安全查詢預算，無法確認停播，交下一排程")
            ordered = sorted(ids)
            details = []
            for offset in range(0, len(ordered), 50):
                details.extend(fetch_video_details(ordered[offset:offset + 50]))
            if {v.id for v in details} != ids:
                raise NotReadyYet("搜尋與影片詳情未一致，無法確認今日無公開節目")
            found = [v for v in details if v.date == target and is_target(v.title)]
            if found:
                return order_parts(found)
    except (Done, NotReadyYet):
        raise
    except Exception as exc:
        if require_details or verify_absence:
            raise NotReadyYet(f"YouTube 查詢失敗，不能判定停播：{str(exc)[:180]}") from exc
        raise
    return []


def part_marker(n, video):
    """多支影片接成一份逐字稿時，第 2 支起前面加一行標記（講者沒說這句話，pipeline 與複核都看得出是分隔）。"""
    at = f"{video.started_at.astimezone(TAIPEI):%H:%M} 開播" if video.started_at else "開播時間不明"
    return f"【直播中斷後的第 {n} 支影片（{at}）】"


def join_parts(videos, texts):
    """純函式：各支影片的逐字稿依先後接成一份。只有一支時原樣回傳，和以前完全相同。"""
    if len(texts) == 1:
        return texts[0]
    out = [texts[0].strip()]
    for n, (v, t) in enumerate(zip(videos[1:], texts[1:]), 2):
        out.append(part_marker(n, v) + "\n" + t.strip())
    return "\n\n".join(out)


def covered_ids(row) -> set:
    """那一列原稿涵蓋哪些影片：影片ID加上來源別名（逗號分隔）。"""
    ids = {str(row.get(COL_ID) or "").strip()}
    ids.update(x.strip() for x in str(row.get(COL_ALIAS) or "").split(","))
    return {x for x in ids if x}


def next_poll_delay(target, now, seen):
    """未出片的午後降頻；已找到直播或查詢失敗仍按一般頻率交接。"""
    delay = max(1, POLL_INTERVAL)
    if seen.get("video") is False and now >= at_taipei(target, SLOW_POLL_AFTER):
        delay = max(delay, IDLE_POLL_INTERVAL)
    # 不跨過最後確認時間，讓本 job 有機會執行終判。
    final = at_taipei(target, NO_SHOW_AFTER)
    if now < final:
        delay = min(delay, max(1, int((final - now).total_seconds())))
    return delay


# ---------------------------------------------------------------- #
# Gemini 聽打
#
# 這是整支程式的核心，也是「免費」的來源：
# Gemini API 可以直接讀公開的 YouTube 網址，自己聽聲音轉文字。
# 不需要字幕（這個頻道根本沒有）、不需要下載影片、不需要瀏覽器，
# 而且 API key 不會過期。
#
# 一小時的直播不能一次送完，輸出會超過單次上限，所以切成 30 分鐘一段，
# 用 start_offset / end_offset 指定範圍分別送出，最後接起來。
# ---------------------------------------------------------------- #
POLL_SECONDS = 10
SEGMENT_TIMEOUT = int(os.environ.get('TRANSCRIPT_SEGMENT_TIMEOUT_SEC', '600'))
BACKGROUND_QUEUE_TIMEOUT = int(os.environ.get('TRANSCRIPT_QUEUE_TIMEOUT_SEC', '120'))
POLL_REQUEST_TIMEOUT = 30
STREAM_READ_TIMEOUT = 90
FALLBACK_TIMEOUT = int(os.environ.get('TRANSCRIPT_FALLBACK_TIMEOUT_SEC', '180'))
MIN_SPLIT_SECONDS = 5 * 60
MAX_ROUNDS = 3
RETRY_WAIT = (30, 90)           # 兩次合計超過一分鐘，順便避開每分鐘額度限制
# 免費層每分鐘輸入 token 上限（2026/11/06：gemini-3.5-flash-lite 為 250,000，依金鑰所屬專案與模型計算）。
# 五段 15 分鐘的影片幾乎連續送出，同一把金鑰一分鐘內累計超過上限，第 5 段回 429 才換金鑰。
# 現在送出前先估這一段的輸入量：同一把金鑰最近一分鐘加上去會超過安全線就換一把有空間的；都沒空間才等。
INPUT_TPM = int(os.environ.get("TRANSCRIPT_INPUT_TPM", "250000"))
INPUT_TPM_SAFETY = float(os.environ.get("TRANSCRIPT_INPUT_TPM_SAFETY", "0.85"))
INPUT_TOKENS_PER_SEC = float(os.environ.get("TRANSCRIPT_INPUT_TOKENS_PER_SEC", "100"))  # 低解析度影片＋聲音的保守估計；跑過一段後改用實際值
TPM_WINDOW_SEC = 62
PROBE_PROMPT = "請只回覆：OK"
PROBE_TIMEOUT = int(os.environ.get("KEY_PROBE_TIMEOUT_SECONDS", "30"))
NON_RETRYABLE = {401, 403, 404}  # 金鑰無效、沒權限、模型不存在：重試不會成功
# 串流連線被中途切斷時，從中斷處接續幾次（實測約 4 分半就會斷一次）。
STREAM_RESUME_ATTEMPTS = 3
STREAM_RESUME_WAIT = 5
# 第二條通道（generateContent 串流）在第一個字出來前不會送任何事件，空窗要比 Interactions 長。
CLASSIC_READ_TIMEOUT = int(os.environ.get('TRANSCRIPT_CLASSIC_READ_TIMEOUT_SEC', '180'))
# 走哪一條通道。寫在模組層：每一輪探詢都會重建 Transcriber，切換之後這次執行不必每輪再撞一次。
# 預設 generateContent；TRANSCRIPT_CHANNEL=interactions 才測試背景通道。
_CHANNEL = {"classic": os.environ.get("TRANSCRIPT_CHANNEL", "classic").strip().lower() != "interactions"}

# 503 是暫時服務問題，不代表金鑰失效或配額用盡；有限重試後再使用備援。
OVERLOAD_HINTS = ("high demand", "overloaded", "unavailable", "try again later",
                  "resource exhausted", "server is busy", "temporarily")


TAIL_MERGE_SECONDS = int(os.environ.get('TRANSCRIPT_TAIL_MERGE_SEC', '120'))


def plan_segments(duration_sec, segment_seconds, min_tail=TAIL_MERGE_SECONDS):
    """純函式：切段計畫 [(開始秒, 結束秒)]。

    2026/11/10：影片長 1:00:01，第 5 段只剩 1:00:00–1:00:01 一秒，Gemini 每次回 400 INVALID_ARGUMENT，
    前 4 段早已完成，卻每三分鐘重試一次、拖了二十多分鐘。片尾不足 min_tail 秒的零頭併進前一段
    （前一段最多多出 2 分鐘，遠低於模型輸出上限），不再單獨送一段幾乎沒有內容的片段。"""
    duration_sec = max(0, int(duration_sec or 0))
    plan = [(s, min(s + segment_seconds, duration_sec)) for s in range(0, duration_sec, segment_seconds)]
    if len(plan) > 1 and plan[-1][1] - plan[-1][0] < min_tail:
        tail = plan.pop()
        plan[-1] = (plan[-1][0], tail[1])
    return plan


def _err(exc):
    """SDK 的 HTTP 錯誤帶 status_code 與 body；連線錯誤則沒有 status_code。"""
    status = getattr(exc, "status_code", None)
    if status is None and isinstance(getattr(exc, "code", None), int):
        status = exc.code                 # generateContent 那條通道的 APIError
    body = getattr(exc, "body", None)
    return status, (str(body) if body else f"{type(exc).__name__}: {exc}")


def _is_overload(status, message: str) -> bool:
    """這個失敗是不是「模型現在忙不過來」。

    503 一律算；api_error 帶 high demand 那類措辭也算。
    要注意不能把 429（額度）誤判進來——那是兩回事，處理方式也不同：
    額度要核對專案配額，負載過高要有限退避後再試。
    """
    if status == 429:
        return False
    low = (message or "").lower()
    if status == 503:
        return True
    return any(k in low for k in OVERLOAD_HINTS)


def _is_daily_quota(message: str) -> bool:
    low = (message or "").lower()
    return any(k in low for k in ("perday", "per day", "per_day", "daily"))


def _quota_summary(message: str) -> str:
    found = re.findall(
        r"Quota exceeded for metric: (?:[\w.-]+/)?([\w.-]+), limit: (\d+)(?:, model: ([\w.-]+))?",
        message or "")
    return "；".join(f"{metric}, limit: {limit}" + (f", model: {model}" if model else "")
                     for metric, limit, model in found)


# 聽打請求的「封套」回聲（v54，2026/09/23）。
# 9/23 正式逐字稿第 10 段混進「請聽打這段影片0:00:00到0:30:00的完整逐字稿。可能出現的專有名詞：……」，
# 那是我們自己送出的請求文字被模型照抄回來，不是節目內容。只拿掉能確證是這份模板的兩種字串：
#   一、「請聽打這段影片 h:mm:ss 到 h:mm:ss 的完整逐字稿」——時間格式與句型都是 _request 組出來的；
#   二、「可能出現的專有名詞：」後面接的逗號清單（四項以上、每項不超過 16 字、不含句號）。
# 講者講的話不會是這兩種形狀，所以不會誤刪；其他疑似回聲一律不猜，留給人工複核。
# pipeline.py 的 strip_transcribe_echo 與 Apps Script 的 stripTranscribeEcho_ 是同一組規則。
_TX_ECHO_PROMPT = re.compile(r'請聽打這段影片\s*\d{1,2}:\d{2}:\d{2}\s*到\s*\d{1,2}:\d{2}:\d{2}\s*的完整逐字稿[。．.]?[ \t]*\n?')
_TX_ECHO_VOCAB = re.compile(r'可能出現的專有名詞\s*[：:]\s*(?:[^,，、\s。！？\n]{1,16}\s*[,，、]\s*){3,}[^,，、\s。！？\n]{1,16}[。．.]?[ \t]*\n?')

# v95：只移除獨立一行的轉錄分段標頭，保留句中時間與節目原話。
_TX_SEGMENT_HEADER = re.compile('(?m)^[ \\t]*(?:#{1,6}[ \\t]*)?(?:[【\\[(（][ \\t]*)?\\d{1,2}:[0-5]\\d:[0-5]\\d[ \\t]*(?:[-–—~～]|到|至)[ \\t]*\\d{1,2}:[0-5]\\d:[0-5]\\d(?:[ \\t]*[】\\])）])?[ \\t]*(?:\\r?\\n|$)')

def strip_transcribe_echo(text):
    """回傳 (乾淨文字, 被拿掉的片段清單)。"""
    removed = []

    def cut(m):
        removed.append(m.group(0).strip()[:80])
        return ''
    out = _TX_SEGMENT_HEADER.sub(cut, _TX_ECHO_VOCAB.sub(cut, _TX_ECHO_PROMPT.sub(cut, str(text or ''))))
    return out, removed


def _output_text(result) -> str:
    text = getattr(result, "output_text", None)
    if text:
        return text
    parts = []
    for step in getattr(result, "steps", None) or []:
        if getattr(step, "type", None) != "model_output":
            continue
        for content in getattr(step, "content", None) or []:
            if getattr(content, "type", None) == "text":
                parts.append(getattr(content, "text", "") or "")
    return "".join(parts)


class Transcriber:
    """用 Gemini 把一支 YouTube 影片聽打成逐字稿。

    額度依 Google 專案與模型計算；同一專案的多把金鑰不會增加配額。
    503 是暫時過載，先輪替可用金鑰，再退避重試，最後才使用備援模型。
    """

    def __init__(self, keys, model=GEMINI_MODEL, fallback=None,
                 segment_minutes=SEGMENT_MINUTES, fps=VIDEO_FPS, probe=True):
        try:
            from google import genai
        except ImportError:
            raise SystemExit(
                "沒有安裝 google-genai。請執行：pip install google-genai")
        self.keys = list(keys) or [""]
        self.clients = []
        for k in self.keys:
            c = genai.Client(api_key=k or "dummy",
                             http_options={"retry_options": {"attempts": 1}})
            # SDK 自己的重試會把「換下一把金鑰」拖慢好幾分鐘，關掉自己控。
            if hasattr(c, "interactions") and hasattr(c.interactions, "sdk_configuration"):
                c.interactions.sdk_configuration.retry_config = None
            self.clients.append(c)
        chain = list(GEMINI_FALLBACK_MODELS if fallback is None else
                     ([fallback] if isinstance(fallback, str) else list(fallback)))
        self.models = [model] + [m for m in chain if m and m != model]
        self.model_index = 0
        self.key_index = 0
        self.segment_seconds = max(segment_minutes, 5) * 60
        self.fps = fps
        self.probe_enabled = probe
        self.exhausted = set()          # (金鑰編號, 模型) 額度已用完
        self.stream_models = set()      # 不支援 background 的模型，改用串流
        self.healthy_until = {}
        self.models_used = []
        self.keys_used = []
        self.tpm_log = {}               # (金鑰編號, 模型) → [[送出時間, 輸入 token], ...]，只留最近一分鐘
        self.tokens_per_sec = INPUT_TOKENS_PER_SEC

    @property
    def model(self):
        return self.models[self.model_index]

    @property
    def client(self):
        return self.clients[self.key_index]

    # ---- 對外 ---- #
    def transcribe(self, video_url: str, duration_sec: int, cache=None) -> str:
        """把整支影片聽打成逐字稿。

        cache：跨次重試共用的「已完成片段」。以 15 分鐘切段，如果第 1 段成功、
        第 2 段遇到模型壅塞，沒有快取的話下一輪會把第 1 段整個重做——那既浪費
        額度，也讓每一輪都更容易再撞上壅塞。有了它，重試只補還沒完成的那幾段。
        """
        self.models_used, self.keys_used = [], []
        done = cache if cache is not None else {}
        sections = []
        plan = plan_segments(duration_sec, self.segment_seconds)
        total = max(1, len(plan))
        for n, (start, end) in enumerate(plan, 1):
            key = (start, end)
            if key in done:
                log(f"  第 {n}/{total} 段　{hms(start)}–{hms(end)}　沿用上一輪已完成的結果")
                sections.append(done[key])
                continue
            log(f"  第 {n}/{total} 段　{hms(start)}–{hms(end)}")
            if time.monotonic() - RUN_STARTED > TIME_BUDGET - 60:
                raise NotReadyYet('本輪時間不足，已完成片段保留，下一棒接續')
            text = self._range(video_url, start, end)
            block = text.strip()  # 時間只記在日誌與快取鍵，不混入節目原文。
            done[key] = block
            sections.append(block)
        return "\n\n".join(sections)

    def summary(self) -> str:
        return (f"模型 {'、'.join(self.models_used) or self.model}"
                f"　金鑰 #{'、#'.join(str(k) for k in self.keys_used) or 1}")

    def _timeout(self):
        left = TIME_BUDGET - (time.monotonic() - RUN_STARTED) - 30
        if left <= 0:
            raise NotReadyYet('本輪時間預算用盡，已完成片段保留')
        model_limit = FALLBACK_TIMEOUT if self.model_index else SEGMENT_TIMEOUT
        return max(1, min(model_limit, left))

    # ---- 每分鐘輸入上限 ---- #
    def _tpm_entries(self, key):
        now = time.monotonic()
        lst = self.tpm_log.setdefault((key, self.model), [])
        lst[:] = [e for e in lst if now - e[0] < TPM_WINDOW_SEC]
        return lst

    def _tpm_used(self, key):
        return sum(e[1] for e in self._tpm_entries(key))

    def _tpm_wait(self, key, need):
        """這把金鑰要等幾秒，最近一分鐘的量加上 need 才會在安全線以下。need 本身就超過時不等（單段無法再省）。"""
        cap = INPUT_TPM * INPUT_TPM_SAFETY
        entries = sorted(self._tpm_entries(key))
        used = sum(e[1] for e in entries)
        if used + need <= cap or need >= cap:
            return 0.0
        now = time.monotonic()
        for t, tokens in entries:
            used -= tokens
            if used + need <= cap:
                return max(0.0, TPM_WINDOW_SEC - (now - t))
        return 0.0

    def _tpm_order(self, order, need):
        """有空間的金鑰排前面（目前這把有空間就沿用）；都沒有空間就等最快空出來的那一把。"""
        if not INPUT_TPM or len(order) == 0:
            return order
        waits = {k: self._tpm_wait(k, need) for k in order}
        roomy = [k for k in order if waits[k] == 0]
        if roomy:
            if roomy[0] != order[0]:
                log(f"    金鑰 #{order[0] + 1} 最近一分鐘已送約 {self._tpm_used(order[0]):,} tokens，"
                    f"這段約 {need:,}，改用金鑰 #{roomy[0] + 1} 避開每分鐘輸入上限")
            return roomy + [k for k in order if k not in roomy]
        k = min(order, key=lambda x: waits[x])
        wait = waits[k]
        try:
            left = self._timeout()
        except NotReadyYet:
            left = 0
        if wait > 0 and left > wait + 60:
            log(f"    每把金鑰最近一分鐘都接近輸入上限（{INPUT_TPM:,} tokens），等 {wait:.0f} 秒後用金鑰 #{k + 1} 送出")
            time.sleep(wait)
        return [k] + [x for x in order if x != k]

    def _tpm_note(self, key, tokens):
        entry = [time.monotonic(), int(tokens)]
        self._tpm_entries(key).append(entry)
        return entry

    # ---- 內部 ---- #
    def _available(self):
        return [i for i in range(len(self.keys)) if (i, self.model) not in self.exhausted]

    def _next_model(self, why: str) -> bool:
        """換下一個還能用的模型。沒得換就回 False。"""
        old = self.model
        for nxt in range(self.model_index + 1, len(self.models)):
            if all((k, self.models[nxt]) in self.exhausted for k in range(len(self.keys))):
                continue
            self.model_index = nxt
            self.key_index = (self._available() or [0])[0]
            log(f"  {old} {why}，改用 {self.model}")
            return True
        return False

    def _range(self, video_url, start, end) -> str:
        # 每個新片段重新試主模型；一次 503 不讓主模型整輪退出。
        self.model_index = 0
        while True:
            try:
                text, complete = self._request(video_url, start, end)
                break
            except QuotaExhausted as e:
                # 這個模型所有金鑰都沒額度了。額度是每個模型分開算的，換模型有用。
                if not self._next_model(f"所有金鑰額度用完（{e}）"):
                    raise
            except ModelOverloaded as e:
                if not self._next_model(f"可用金鑰暫時過載（{e}）"):
                    # 每個模型都在忙。這是暫時的，交給外層的輪詢迴圈三分鐘後再試，
                    # 比在這裡繼續重送有用得多——而且不會把這一集判成失敗。
                    raise NotReadyYet(
                        f"所有模型（{'、'.join(self.models)}）目前都負載過高。"
                        f"這是 Google 端的暫時壅塞，等下一輪重試。")

        if self.model not in self.models_used:
            self.models_used.append(self.model)
        if self.key_index + 1 not in self.keys_used:
            self.keys_used.append(self.key_index + 1)

        if complete:
            return text
        if end - start < MIN_SPLIT_SECONDS * 2:
            raise NotReadyYet(f"{hms(start)}–{hms(end)} 輸出截斷且無法再切分；不將半稿當作完整片段")
        mid = (start + end) // 2
        log(f"  {hms(start)}–{hms(end)} 輸出被截斷，切成兩段重做")
        return self._range(video_url, start, mid) + "\n\n" + self._range(video_url, mid, end)

    def _request(self, video_url, start, end):
        """送出一段影片並等結果，回傳 (逐字稿, 是否完整)。

        失敗處理，依「這個失敗是誰造成的」分流：
          模型負載過高　→ 本輪換下一把，不標壞；全部過載且有備援時立即換模型。
                          最後模型維持有限退避，仍過載交由下一輪接續。
          額度用完　　　→ 429／每日額度 → 標記這把金鑰在這個模型用完，換下一把；
                          全部用完就 QuotaExhausted，由上層換模型。
          其他可重試　　→ 400、逾時、連線錯誤 → 換下一把金鑰重送
          401/404/非額度的 403 → 直接失敗，重試沒有用

        fps：實測帶 fps 的片段可能一直回 400「invalid argument」，不帶就成功，
        所以帶 fps 失敗後這一段改成不帶重送。
        """
        use_fps = self.fps > 0
        prompt = (f"請聽打這段影片 {hms(start)} 到 {hms(end)} 的完整逐字稿。\n"
                  f"可能出現的專有名詞：{vocabulary()}")
        multi = len(self.keys) > 1
        attempt = 0
        last_error = ""
        quota_rounds = 0
        overload_seen = False

        skip_wait = False
        for round_no in range(1, MAX_ROUNDS + 1):
            if skip_wait:
                skip_wait = False       # 剛換通道，不是同一個問題，不必先等
            elif round_no > 1:
                wait = RETRY_WAIT[min(round_no - 2, len(RETRY_WAIT) - 1)]
                log(f"    {'所有金鑰這一輪都失敗，' if multi else ''}{wait} 秒後重送")
                time.sleep(wait)

            keys = self._available()
            if not keys:
                raise QuotaExhausted(f"所有金鑰在 {self.model} 的額度都已用完：{last_error}")
            first = keys.index(self.key_index) if self.key_index in keys else 0
            order = keys[first:] + keys[:first]
            need = int((end - start) * self.tokens_per_sec) + 2000   # 影片＋聲音＋提示詞與詞表
            order = self._tpm_order(order, need)

            all_quota = True
            overloaded_keys = 0
            same = []                   # 這一輪每把金鑰的非額度錯誤，用來認「大家都一樣」
            for pos, key in enumerate(order):
                if (key, self.model) in self.exhausted:
                    continue
                self.key_index = key
                tag = f"，金鑰 #{key + 1}" if multi else ""

                try:
                    ok, why, is_quota = self._probe(key)
                except ModelOverloaded as exc:
                    all_quota = False
                    overload_seen = True
                    overloaded_keys += 1
                    last_error = str(exc)[:200]
                    log(f"    金鑰 #{key + 1} 快速檢查暫時過載，換下一把：{last_error}")
                    continue
                if not ok:
                    last_error = f"金鑰 #{key + 1} 快速檢查未通過（{self.model}）：{why}"
                    log(f"    {last_error}")
                    if not is_quota:
                        all_quota = False
                    continue

                attempt += 1
                processing = {"type": "static",
                              "start_offset": f"{start}s", "end_offset": f"{end}s"}
                if use_fps:
                    processing["fps"] = self.fps
                request = {
                    "model": self.model,
                    "system_instruction": SYSTEM_INSTRUCTION,
                    "input": [
                        {"type": "video", "uri": video_url,
                         "processing": processing, "resolution": "low"},
                        {"type": "text", "text": prompt},
                    ],
                    "generation_config": {"thinking_level": "low",
                                          "max_output_tokens": 65536},
                }
                log(f"    送出 {hms(start)}–{hms(end)}（第 {attempt} 次{tag}"
                    f"{('，fps=' + str(self.fps)) if use_fps else ''}）")
                sent = self._tpm_note(key, need)
                try:
                    result = self._run(request)
                except Exception as exc:
                    if isinstance(exc, AuthenticationConflict):
                        raise
                    status, message = _err(exc)
                    low = message.lower()
                    is_quota_403 = status == 403 and any(
                        k in low for k in ("quota", "exhausted", "ratelimit", "rate_limit"))
                    if status in NON_RETRYABLE and not is_quota_403:
                        raise
                    if _is_overload(status, message):
                        all_quota = False
                        overload_seen = True
                        overloaded_keys += 1
                        last_error = f"HTTP {status}：{message[:200]}"
                        log(f"    暫時過載，不停用模型或金鑰，換下一把：{last_error}")
                        continue
                    if isinstance(exc, NotReadyYet):
                        raise
                    if self.model_index and (isinstance(exc, TimeoutError) or 'timeout' in low or 'timed out' in low):
                        raise NotReadyYet('備援模型等待逾時；已完成片段保留，下一輪優先重試主模型') from exc
                    if status == 429 or is_quota_403:
                        detail = _quota_summary(message) or message[:300]
                        if _is_daily_quota(message) or is_quota_403:
                            self.exhausted.add((key, self.model))
                        else:
                            sent[1] = max(sent[1], INPUT_TPM)   # 每分鐘上限：這把一分鐘內視為已滿，不馬上再選它
                    else:
                        all_quota = False
                        detail = message[:300]
                        same.append(f"{status}:{message[:80]}")
                        if status == 400 and use_fps:
                            use_fps = self._drop_fps(message)
                    last_error = f"HTTP {status}：{detail}"
                    log(f"    失敗　{last_error}")
                    continue

                # 失敗不一定是拋例外。負載過高時 API 常常是「正常回應、
                # status=failed、錯誤訊息放在 errors 裡」——2026/09/17 那次就是
                # 走這條路，所以這裡也要認 high demand，否則會一路輪金鑰到放棄。
                status = str(getattr(result, "status", "") or "")
                errors = getattr(result, "errors", None)
                text = _output_text(result)
                if status in ("failed", "cancelled") or not text.strip():
                    detail = str(errors) if errors else (status or "無輸出")
                    if _is_overload(None, detail):
                        all_quota = False
                        overload_seen = True
                        overloaded_keys += 1
                        last_error = detail[:200]
                        log(f"    暫時過載，不停用模型或金鑰，換下一把：{last_error}")
                        continue
                    all_quota = False
                    last_error = f"狀態 {status or '無輸出'}：{detail[:200]}"
                    log(f"    失敗　{last_error}")
                    if use_fps:
                        use_fps = self._drop_fps(detail)
                    continue

                self.healthy_until[(key, self.model)] = time.monotonic() + 300
                actual = int(getattr(result, "input_tokens", 0) or 0)
                if actual > 0:
                    sent[1] = actual
                    self.tokens_per_sec = max(20.0, actual / max(1, end - start))
                    log(f"    完成，輸入 {actual:,} tokens（金鑰 #{key + 1} 最近一分鐘 {self._tpm_used(key):,}／上限 {INPUT_TPM:,}）")
                complete = status not in ("incomplete", "budget_exceeded", "max_tokens")
                # 模型把請求文字照抄回來時拿掉（見 strip_transcribe_echo）。整段只剩回聲＝這一段沒有聽打到，當失敗重送。
                text, echo = strip_transcribe_echo(text)
                if echo:
                    log(f"    {hms(start)}–{hms(end)} 回應混入聽打請求文字 {len(echo)} 處，已拿掉：{echo[0][:40]}…")
                    if not text.strip():
                        all_quota = False
                        last_error = "回應只有聽打請求的回聲，沒有逐字稿"
                        log(f"    失敗　{last_error}")
                        continue
                return text, complete

            if overloaded_keys == len(order) and self.model_index + 1 < len(self.models):
                raise ModelOverloaded("本輪所有可用金鑰均過載，立即試備援，跳過主模型後續退避：" + last_error)

            if all_quota:
                quota_rounds += 1
                if quota_rounds >= 2:
                    raise QuotaExhausted(f"連續兩輪所有金鑰都回額度錯誤：{last_error}")
            else:
                quota_rounds = 0

            # 每一把金鑰都回同一個錯誤，問題不在金鑰，再輪兩輪只是白等、白花額度
            # （2026/10/05：三把各 3 次，每次探詢空轉 4 分鐘）。還沒換過通道就換，換過了就收手。
            if len(order) > 1 and len(same) == len(order) and len(set(same)) == 1:
                if _CHANNEL["classic"]:
                    log("    每一把金鑰都回同一個錯誤，不是金鑰問題；這一輪不再重送")
                    break
                _CHANNEL["classic"] = True
                skip_wait = True
                log("    每一把金鑰都回同一個錯誤，不是金鑰問題；改走 generateContent 通道重送")

        if overload_seen:
            raise ModelOverloaded(last_error)
        raise RuntimeError(f"Gemini 轉錄 {hms(start)}–{hms(end)} 重試 {attempt} 次仍失敗。"
                           f"最後錯誤：{last_error}")

    def _drop_fps(self, message) -> bool:
        if "fps" in str(message).lower():
            log(f"    API 不接受 fps={self.fps}，之後所有片段改用預設取樣")
            self.fps = 0
        else:
            log("    這一段改成不指定 fps 重送")
        return False

    def _run(self, request):
        """預設 generateContent；明設 Interactions 時遇認證衝突立即切換同一金鑰。"""
        try:
            return self._run_channel(request)
        except Exception as exc:
            status, message = _err(exc)
            if status != 400 or "multiple authentication credentials" not in message.lower():
                raise
            if _CHANNEL["classic"]:
                raise AuthenticationConflict(
                    "generateContent 仍回認證衝突，停止本棒並保留已完成片段；請檢查服務與認證設定") from exc
            _CHANNEL["classic"] = True
            log("    Interactions 認證衝突，立即以同一金鑰改走 generateContent")
            return self._run(request)

    def _run_channel(self, request):
        """送出請求並取得結果。

        明設 Interactions 時，長影片走背景模式再輪詢。
        部分模型（實測 gemini-3.5-flash-lite）不支援背景，會立刻回 HTTP 400
        「does not support background interactions」——那種請求沒被處理、不佔額度，
        所以直接改用串流重送，不算一次重試，之後這個模型都走串流。

        2026/10/05 起背景工作建立成功，但查結果（GET /interactions/{id}）一律回 HTTP 400
        「Multiple authentication credentials received」——實測只指定一把金鑰仍失敗，疑似通道問題，
        換金鑰重送也一樣。同一天 Interactions 的串流也收不到結果（一次開了 10 分鐘沒有完成、
        一次 90 秒沒有回應），所以遇到就取消背景工作，這次執行改走 generateContent（見 _run_classic）。
        """
        if _CHANNEL["classic"]:
            return self._run_classic(request)
        if self.model not in self.stream_models:
            try:
                interaction = self.client.interactions.create(**request, background=True, timeout=min(60, self._timeout()))
            except Exception as exc:
                status, message = _err(exc)
                if not (status == 400 and "does not support background" in message.lower()):
                    raise
                self.stream_models.add(self.model)
                log(f"    {self.model} 不支援背景模式，改用串流")
            else:
                try:
                    return self._wait(interaction)
                except BackgroundUnavailable as exc:
                    _CHANNEL["classic"] = True
                    log(f"    背景結果查不回來（{str(exc)[:80]}），已取消背景工作，改走 generateContent 通道")
                    return self._run(request)
        return self._run_stream(request)

    def _run_classic(self, request):
        """第二條通道：generateContent 串流。同一把金鑰、同一個模型，不經過 Interactions。

        一樣直接讀 YouTube 網址，用 video_metadata 指定起訖秒數。沒有工作 ID，中斷不能接續：
        斷線或逾時就整段失敗，由 _request 換下一把重送。
        """
        from google.genai import types
        video, prompt = request["input"][0], request["input"][1]["text"]
        proc = video.get("processing") or {}
        meta = {"start_offset": proc.get("start_offset"), "end_offset": proc.get("end_offset")}
        if proc.get("fps"):
            meta["fps"] = proc["fps"]
        deadline = time.monotonic() + self._timeout()
        config = {
            "system_instruction": request["system_instruction"],
            "max_output_tokens": request["generation_config"]["max_output_tokens"],
            "media_resolution": types.MediaResolution.MEDIA_RESOLUTION_LOW,
            "http_options": types.HttpOptions(
                timeout=int(max(1, min(CLASSIC_READ_TIMEOUT, self._timeout())) * 1000)),
        }
        if re.search(r"gemini-3(?:\.|-)", self.model):
            config["thinking_config"] = types.ThinkingConfig(thinking_level="low")
        contents = types.Content(role="user", parts=[
            types.Part(file_data=types.FileData(file_uri=video["uri"]),
                       video_metadata=types.VideoMetadata(**meta)),
            types.Part(text=prompt),
        ])
        stream = self.client.models.generate_content_stream(
            model=self.model, contents=contents, config=types.GenerateContentConfig(**config))
        parts, finish, blocked, input_tokens = [], "", "", 0
        try:
            for chunk in stream:
                usage = getattr(chunk, "usage_metadata", None)
                if usage is not None and getattr(usage, "prompt_token_count", None):
                    input_tokens = int(usage.prompt_token_count)
                if time.monotonic() > deadline:
                    raise NotReadyYet('本段聽打時間已到，已完成片段保留，下輪優先重試主模型')
                blocked = str(getattr(getattr(chunk, "prompt_feedback", None), "block_reason", "") or blocked)
                for cand in getattr(chunk, "candidates", None) or []:
                    for part in getattr(getattr(cand, "content", None), "parts", None) or []:
                        # 思考內容不是逐字稿
                        if getattr(part, "text", None) and not getattr(part, "thought", False):
                            parts.append(part.text)
                    reason = getattr(cand, "finish_reason", None)
                    if reason:
                        finish = str(getattr(reason, "name", reason))
        finally:
            close = getattr(stream, "close", None)
            if close:
                close()
        text = "".join(parts)
        if finish == "STOP":
            return _StreamResult(status="completed", output_text=text, input_tokens=input_tokens)
        if finish == "MAX_TOKENS":
            return _StreamResult(status="max_tokens", output_text=text, input_tokens=input_tokens)
        return _StreamResult(status="failed", output_text="",
                             errors=f"generateContent 未正常結束：{finish or blocked or '串流在完成前結束'}")

    def _wait(self, interaction):
        """背景模式：輪詢到結束。"""
        deadline = time.monotonic() + self._timeout()
        queue_deadline = time.monotonic() + BACKGROUND_QUEUE_TIMEOUT
        next_log = time.monotonic() + 30
        while str(getattr(interaction, "status", "")) in ("queued", "in_progress"):
            queued_too_long = str(interaction.status) == 'queued' and time.monotonic() > queue_deadline
            if time.monotonic() > deadline or queued_too_long:
                # 放棄前先取消，否則背景工作還在跑、還在計額度。
                try:
                    self.client.interactions.cancel(id=interaction.id, timeout=10)
                except Exception:
                    pass
                if queued_too_long:
                    raise ModelOverloaded('背景排隊超過兩分鐘，已要求取消')
                raise TimeoutError('Gemini 等待逾時，已要求取消背景工作')
            if time.monotonic() >= next_log:
                log(f"    Gemini 背景狀態 {interaction.status}，仍在等待；單段上限 {SEGMENT_TIMEOUT // 60} 分鐘")
                next_log = time.monotonic() + 30
            time.sleep(POLL_SECONDS)
            try:
                interaction = self.client.interactions.get(id=interaction.id, timeout=max(1, min(POLL_REQUEST_TIMEOUT, deadline-time.monotonic(), self._timeout())))
            except Exception as exc:
                code, message = _err(exc)
                if code is None or code in (429, 500, 502, 503, 504):
                    log(f"    背景查詢暫時失敗，續查同一工作，不重送影片：{message[:100]}")
                    continue
                try:
                    self.client.interactions.cancel(id=interaction.id, timeout=10)
                except Exception:
                    pass
                if code == 400 and "multiple authentication credentials" in message.lower():
                    raise BackgroundUnavailable(message) from exc
                raise
        return interaction

    def _run_stream(self, request):
        """串流模式：連線開著，邊收邊累積文字，直到 interaction.completed。

        事件的形狀不能猜，這是實際的樣子：
            event.event_type == "step.delta"          → event.delta.text 才是文字
            event.event_type == "interaction.completed" → event.interaction.status 才是最終狀態
            event.event_type == "error"                → event.error
        我第一版寫成讀 event.delta 與 event.status，結果一個字都沒收到，
        於是每一段都被判成「無輸出」而失敗（2026/09/19 實測）。

        另外長影片處理期間連線會被中途切斷（實測約 4 分半後
        「peer closed connection without sending complete message body」）。
        這時用 interaction ID ＋ 最後一個 event_id 從中斷處接續，
        已收到的文字保留、不重送影片、不多花額度。
        """
        client = self.client
        deadline = time.monotonic() + self._timeout()
        stream = client.interactions.create(**request, stream=True, timeout=min(STREAM_READ_TIMEOUT, self._timeout()))
        parts, completed = [], None
        interaction_id = last_event_id = None
        step_type = None
        resumes = 0

        while True:
            disconnect = None
            try:
                for event in stream:
                    if time.monotonic() > deadline:
                        raise NotReadyYet('本段聽打時間已到，已完成片段保留，下輪優先重試主模型')
                    ev_id = getattr(event, "event_id", None)
                    if ev_id:
                        last_event_id = ev_id
                    kind = getattr(event, "event_type", None)
                    if kind == "interaction.created":
                        interaction_id = getattr(
                            getattr(event, "interaction", None), "id", None) or interaction_id
                    elif kind in ("step.start", "step.started"):
                        # 只收模型輸出那一步的文字；使用者輸入若被串流回來不能當逐字稿（v54）。
                        step_type = getattr(getattr(event, "step", None), "type", None)
                    elif kind == "step.delta":
                        delta = getattr(event, "delta", None)
                        if getattr(delta, "type", None) == "text" and step_type in (None, "model_output"):
                            parts.append(getattr(delta, "text", "") or "")
                    elif kind == "interaction.completed":
                        completed = getattr(event, "interaction", None)
                    elif kind == "error":
                        return _StreamResult(status="failed", output_text="",
                                             errors=getattr(event, "error", None))
            except Exception as exc:
                if isinstance(exc, NotReadyYet):
                    if interaction_id:
                        try:
                            client.interactions.cancel(id=interaction_id, timeout=10)
                        except Exception:
                            pass
                    raise
                status, message = _err(exc)
                # 只有「連線中斷」（沒有 HTTP 狀態碼）而且拿得到 interaction ID 才接續
                if status is not None or not interaction_id or resumes >= STREAM_RESUME_ATTEMPTS:
                    if interaction_id:
                        try:
                            client.interactions.cancel(id=interaction_id, timeout=10)
                        except Exception:
                            pass
                    raise
                disconnect = message
            finally:
                close = getattr(stream, "close", None)
                if close:
                    close()

            if disconnect is None:
                break
            resumes += 1
            log(f"    串流中斷（{disconnect[:100]}），{STREAM_RESUME_WAIT} 秒後從中斷處接續（第 {resumes} 次）")
            time.sleep(STREAM_RESUME_WAIT)
            if last_event_id is None:
                parts.clear()      # 還沒收到可定位的事件：從頭收，避免文字重複
            stream = client.interactions.get(id=interaction_id, stream=True,
                                             last_event_id=last_event_id,
                                             timeout=max(1, min(STREAM_READ_TIMEOUT, deadline-time.monotonic(), self._timeout())))

        if completed is None:
            raise RuntimeError("串流在收到完成事件前就結束了")
        text = "".join(parts) or _output_text(completed)
        return _StreamResult(status=str(getattr(completed, "status", "")),
                             output_text=text,
                             errors=getattr(completed, "errors", None))

    def _probe(self, key):
        """送一個極小的文字請求，幾秒內確認這把金鑰＋模型現在可用。

        轉錄一段影片要 1～3 分鐘，額度或金鑰問題常常要等到最後才回報。
        先探一下就能提早換金鑰，省好幾分鐘。通過的金鑰 300 秒內不重複檢查。

        但要知道它的限制：**探得過不代表大請求會成功。**
        小文字請求幾乎不佔容量，模型忙不過來時它照樣 0.7 秒回 OK，
        接著同一把金鑰送 30 分鐘影片就 high demand。所以探測只用來擋掉
        「金鑰壞了／沒額度」，容量問題要靠 _request 那邊認。

        探測本身逾時則是另一回事：連 16 個 token 都回不了，代表整個服務在塞，
        那要當成暫時負載過高（輪完可用金鑰後退避），而不是
        「這把金鑰不行」——後者會讓程式繼續在同一個塞住的模型上輪金鑰。
        """
        if not self.probe_enabled:
            return True, "", False
        if self.healthy_until.get((key, self.model), 0) > time.monotonic():
            return True, "", False
        try:
            self._probe_request(key)
        except Exception as exc:
            if isinstance(exc, AuthenticationConflict):
                raise
            status, message = _err(exc)
            low = message.lower()
            if status == 404:
                raise                     # 模型不存在，換金鑰也沒用
            is_quota = status == 429 or (status == 403 and any(
                k in low for k in ("quota", "exhausted", "ratelimit", "rate_limit")))
            if status in (401, 403) and not is_quota:
                self.exhausted.add((key, self.model))
                return False, f"金鑰無效或沒有權限（HTTP {status}）", False
            if is_quota:
                if _is_daily_quota(message) or status == 403:
                    self.exhausted.add((key, self.model))
                return False, f"額度或速率限制（HTTP {status}）", True
            if _is_overload(status, message) or "timed out" in low or "timeout" in low:
                raise ModelOverloaded(
                    f"快速檢查 {PROBE_TIMEOUT} 秒內沒有回應（{message[:120]}）")
            return False, f"HTTP {status}：{message[:150]}", False
        self.healthy_until[(key, self.model)] = time.monotonic() + 300
        return True, "", False

    def _probe_request(self, key):
        try:
            if _CHANNEL["classic"]:
                return self.clients[key].models.generate_content(
                    model=self.model, contents=PROBE_PROMPT,
                    config={"max_output_tokens": 16,
                            "http_options": {"timeout": PROBE_TIMEOUT * 1000}})
            return self.clients[key].interactions.create(
                model=self.model, input=PROBE_PROMPT,
                generation_config={"max_output_tokens": 16},
                store=False, timeout=PROBE_TIMEOUT)
        except Exception as exc:
            status, message = _err(exc)
            if status != 400 or "multiple authentication credentials" not in message.lower():
                raise
            if _CHANNEL["classic"]:
                raise AuthenticationConflict("快速檢查的 generateContent 仍有認證衝突，停止空轉") from exc
            _CHANNEL["classic"] = True
            log("    快速檢查遇 Interactions 認證衝突，同一金鑰改走 generateContent")
            return self._probe_request(key)


@dataclass
class _StreamResult:
    status: str
    output_text: str
    errors: object = None
    input_tokens: int = 0


# ---------------------------------------------------------------- #
# 一次探詢
# ---------------------------------------------------------------- #
# 已完成片段在本輪共用；設定 TRANSCRIPT_CACHE_DIR 時另以原子存檔跨 job 接續。
_SEGMENT_CACHE = {}


def tick(ss, target: date, force: bool, seen: dict = None) -> bool:
    """敲一次門。

    回 True 代表這一輪真的寫進去了；回 False 代表還沒好，等下一輪。
    已經不必再做的情況一律丟 Done，由呼叫端收掉並結束整個迴圈。
    """
    date_str = target.strftime("%Y/%m/%d")

    # ---- 第一關：試算表。最便宜，而且手動優先一定要排在最前面 ----
    #
    # 順序不能反。先去 YouTube、先呼叫 Gemini 的話，人已經貼好稿的日子
    # 還是會白花額度，甚至可能在寫入那一刻覆蓋掉人工成果。
    ws, header, idx, row = read_state(ss, "", date_str)
    src = source_of(row)
    raw = str(row.get(COL_RAW) or "").strip()

    if src in (SRC_MANUAL, SRC_HOLD):
        if raw:
            work_completion.record_completion('transcript', date_str, source=str(row.get(COL_ID) or 'MANUAL-' + target.strftime('%Y%m%d')))
            raise Done(f"{date_str} 已有手動輸入的逐字稿 {len(raw)} 字"
                       f"（第 {idx} 列，來源「{src}」）。手動優先，自動化停止，不覆蓋。")
        raise Done(f"{date_str} 已標記為「{src}」，等人工貼稿。自動化停止，不介入。")

    extends = False
    if raw and len(raw) >= MIN_TRANSCRIPT:
        # 2026/12/03：自動原稿寫入後才出現（或當時沒抓到）的同日影片，要補成完整稿。
        # 只看自動稿；手動稿上面已停手。查 YouTube 失敗就照舊不重抓。
        missing = []
        if src == SRC_AUTO and YOUTUBE_API_KEY:
            try:
                missing = [v for v in find_videos(target, require_details=True)
                           if v.id not in covered_ids(row)]
            except Exception as e:
                log(f"（核對同日其他影片失敗，維持既有原稿：{str(e)[:120]}）")
        if not missing:
            work_completion.record_completion('transcript', date_str, source=str(row.get(COL_ID) or 'MANUAL-' + target.strftime('%Y%m%d')))
            raise Done(f"{date_str} 已有逐字稿 {len(raw)} 字"
                       f"（第 {idx} 列，來源「{src or '未標記'}」），不重抓。")
        log(f"{date_str} 既有自動原稿沒有涵蓋 {len(missing)} 支同日影片（{'、'.join(v.id for v in missing)}），"
            "等全部影片就緒後重新聽打成完整稿。")
        extends = True

    # ---- 第二關：YouTube。當天的影片出現了沒有、回放好了沒有 ----
    checked_at = datetime.now(TAIPEI)
    final_check = not force and checked_at >= at_taipei(target, NO_SHOW_AFTER)
    videos = find_videos(target, require_details=True, verify_absence=final_check)
    # 呼叫端要分得出「還沒貼出來」與「根本沒有這一集」，見 NO_SHOW_AFTER。
    if seen is not None:
        seen["video"] = bool(videos)
        seen["absence_verified"] = final_check and not videos
    if not videos:
        log(f"{date_str} 的影片還沒出現在頻道清單上（標題要含 {TITLE_KEYWORDS}）。")
        return False

    now = datetime.now(TAIPEI)
    if len(videos) > 1:
        log(f"同一天有 {len(videos)} 支影片（直播中斷重開），依開播時間先後聽打後接成一份：")
    for n, video in enumerate(videos, 1):
        log((f"第 {n} 支　" if len(videos) > 1 else "對到影片：") + video.title)
        log(f"　{video.url}　片長 {hms(video.duration_sec)}　狀態：{video.status_text(now)}")

    if not all(v.detailed for v in videos):
        # RSS 沒有片長與結束時間，判斷不了回放好了沒。硬送給 Gemini 很可能
        # 拿到半截，而那種半截還會被寫進試算表，比等下一輪糟得多。
        raise Done(
            f"{date_str} 只能用 RSS，查不到片長與直播結束時間，無法判斷回放是否就緒。"
            f"請設定 YOUTUBE_API_KEY 之後再跑。", code=1)

    # 每一支都結束、回放好了才開始；還在直播的那一支可能就是接續的內容。
    waiting = [(n, v) for n, v in enumerate(videos, 1) if not v.is_ready(now)]
    if waiting and not force:
        raise NotReadyYet("；".join((f"第 {n} 支" if len(videos) > 1 else "") + v.status_text(now)
                                   for n, v in waiting))
    if waiting:
        log("（--force：略過回放就緒檢查，直接送出）")
    if any(v.duration_sec <= 0 for v in videos):
        raise NotReadyYet("YouTube 還沒算出片長，切段會算錯，等下一輪")

    # ---- 第三關：聽打 ----
    keys = gemini_keys()
    if not keys:
        raise Done("缺少 GEMINI_API_KEY。到 https://aistudio.google.com/apikey 建一把，"
                   "多把可用逗號分隔或用 GEMINI_API_KEY_2、_3 追加。", code=1)

    extra = load_day_vocabulary(ss, date_str)
    if extra:
        log(f"聽打詞表加入近兩週紀錄的股名 {len(extra)} 檔：{'、'.join(extra[:12])}{'…' if len(extra) > 12 else ''}")
    learned, misheard = load_learned_vocabulary()
    if learned or misheard:
        log(f"聽打詞表加入畫面辨識學到的股名 {len(learned)} 檔、易聽錯 {len(misheard)} 組"
            + (f"：{'、'.join(f'{h}→{n}' for h, n in misheard[:6])}" if misheard else ""))

    log(f"Gemini 聽打　模型 {GEMINI_MODEL}"
        + (f"（備援 {'、'.join(GEMINI_FALLBACK_MODELS)}）" if GEMINI_FALLBACK_MODELS else "")
        + f"　金鑰 {len(keys)} 把　每段 {SEGMENT_MINUTES} 分鐘")
    log("轉錄通道：" + ("generateContent 串流" if _CHANNEL["classic"] else "Interactions（可回退）"))

    # 已完成的片段留著跨輪重用。一集切 2～3 段，若第 1 段成功、第 2 段撞上
    # 模型壅塞，沒有這個快取的話下一輪會把第 1 段整個重做——既浪費額度，
    # 也讓每一輪都更容易再撞上壅塞。
    tr = Transcriber(keys)
    texts, done, cache = [], 0, {}
    try:
        for n, video in enumerate(videos, 1):
            if len(videos) > 1:
                log(f"聽打第 {n}／{len(videos)} 支：{video.id}（{hms(video.duration_sec)}）")
            cache = segment_cache_for(video)
            texts.append(tr.transcribe(video.url, video.duration_sec, cache=cache))
            done += len(cache)
        text = join_parts(videos, texts)
    except NotReadyYet:
        raise            # 模型都在忙，交給輪詢迴圈三分鐘後再試
    except (QuotaExhausted, AuthenticationConflict):
        raise            # 額度用完，由 cmd_auto 處理並給明確指示
    except Exception as e:
        # 其他失敗多半也是暫時的（連線、單段逾時）。判成「還沒好」讓下一輪重試，
        # 比讓整個工作亮紅燈有用——下一輪還會沿用已經完成的片段。
        done += len(cache)
        raise NotReadyYet(
            f"{type(e).__name__}: {str(e)[:200]}"
            + (f"（已完成 {done} 段，下一輪會接續）" if done else ""))

    if len(text.strip()) < MIN_TRANSCRIPT:
        raise NotReadyYet(f"聽打結果只有 {len(text.strip())} 字，不像完整的一份，等下一輪")
    short = [v.id for v, t in zip(videos, texts) if len(t.strip()) < MIN_TRANSCRIPT and v.duration_sec >= 300]
    if short:
        raise NotReadyYet(f"影片 {'、'.join(short)} 的聽打結果太短，不像完整的一份，等下一輪")

    first = videos[0]
    parts = f"（{len(videos)} 支影片：{'、'.join(v.id for v in videos)}）" if len(videos) > 1 else ""
    save_transcript(ss, {"id": first.id, "title": first.title, "aliases": [v.id for v in videos]},
                    date_str, text, SRC_AUTO, note=(tr.summary() + parts)[:250], extends=extends)
    write_status_log(ss, "逐字稿補齊同日影片" if extends else "逐字稿自動取得",
                     f"{date_str} {len(text)} 字　{tr.summary()}　{first.title}{parts}"
                     + ("；先前的判讀只用了部分影片，需重跑當日判讀" if extends else ""))
    work_completion.record_completion('transcript', date_str, source=first.id)
    return True


# ---------------------------------------------------------------- #
# 子指令
# ---------------------------------------------------------------- #
def already_marked_status(ss, date_str: str, kind: str) -> bool:
    """今天是不是已經判定過沒有節目。

    判定一次就夠了：後面幾棒排程（12:45、13:10、13:35）直接跳過，
    不必再去敲 YouTube，也不會在系統狀態留下一長串「仍未取得」。
    """
    try:
        rows = sheets_retry(ss.worksheet(STATUS_SHEET).get_all_records)
    except Exception:
        return False
    return any(str(r.get("類別") or "") == kind
               and str(r.get("時間") or "").startswith(date_str) for r in rows)


def already_marked_no_show(ss, date_str: str) -> bool:
    return already_marked_status(ss, date_str, NO_SHOW_KIND)


def planned_no_show(text: str) -> bool:
    """只接受上一集明確說「明天不播／我請假」的話；市場休假討論不算。"""
    compact = re.sub(r"\s+", "", text or "")
    cues = (
        r"明天我(?:要|會)?(?:放假|請假|休息)(?!嗎|呢|？|\?)",
        r"明天(?:我們|節目)?(?:不直播|不播|不上|沒有直播|沒有節目)(?!嗎|呢|？|\?)",
        r"明天怎麼沒有上.{0,50}(?:請假|放假|休息)",
    )
    for cue in cues:
        for match in re.finditer(cue, compact):
            before = compact[max(0, match.start() - 4):match.start()]
            if not re.search(r"(?:如果|假如|假設)$", before):
                return True
    return False


def prior_show_notice(ss, target: date) -> str:
    """目標日是不是主持人預告的請假日；是就回原因（哪一天的節目、哪一句、何時恢復），不是回空字串。

    只讀原始稿，絕不採用可能改寫語意的修飾稿。往前找最近一集有原稿的節目（最多 10 個交易日）：
    請假三天時，第二、三天的前一個交易日都沒有節目，要回到說請假的那一集。
    中間只要有新的一集，就以新的那一集為準。"""
    rows = sheets_retry(video_sheet(ss)[0].get_all_records)
    prior, seen_days = target - timedelta(days=1), 0
    while seen_days < 10:
        if is_trading_day(prior):
            seen_days += 1
            _, row = pick_row(rows, "", prior.strftime("%Y/%m/%d"))
            text = str((row or {}).get(COL_RAW) or "")
            if len(text.strip()) >= MIN_TRANSCRIPT:
                found = show_leave.announced(text, prior)
                if found and target in found["dates"]:
                    return show_leave.reason(target, prior, found)
                first = seen_days == 1
                return (f"{show_leave.label(target)} 沒有影片：{show_leave.label(prior)} 的節目預告隔天停播"
                        if first and planned_no_show(text) else "")
        prior -= timedelta(days=1)
    return ""


def cmd_leave(args) -> int:
    """今天是不是主持人預告的請假日（只讀試算表，不查影片、不呼叫模型）。結果寫 GITHUB_OUTPUT planned=true/false；
    讀不到就當作不是，後面照常。畫面辨識看這個決定要不要同時開跑，請假日不必空等 30 分鐘。"""
    target = args.date or datetime.now(TAIPEI).date()
    why = ""
    try:
        why = prior_show_notice(open_sheets(), target)
    except Exception as e:
        log(f"請假預告讀取失敗，照一般日子處理：{type(e).__name__}")
    log(why or f"{target:%Y/%m/%d} 沒有請假預告")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"planned={'true' if why else 'false'}\n")
    return 0


def cmd_auto(args) -> int:
    target = args.date or datetime.now(TAIPEI).date()
    date_str = target.strftime("%Y/%m/%d")
    log(f"自動抓取　目標日期 {date_str}　頻道 {CHANNEL_ID}")

    closed = why_closed(target)
    if closed and not args.force:
        # 國定假日休市時沒有盤中直播。不擋的話這一天會一路空跑到截止時間，
        # 還會在系統狀態留下「敲了 N 次仍未取得」，看起來像壞掉。
        log(f"{closed}，沒有盤中直播，不執行。（要硬跑請加 --force）")
        return 0

    now = datetime.now(TAIPEI)
    start, until = at_taipei(target, POLL_START), at_taipei(target, POLL_UNTIL)
    if not args.force:
        if now < start:
            log(f"現在 {now:%H:%M}，還沒到 {POLL_START}，不執行。")
            return 0
        if now > until:
            log(f"現在 {now:%H:%M}，已過 {POLL_UNTIL}，今天不再探詢。")
            return 0

    ss = open_sheets()

    if not args.force and already_marked_no_show(ss, date_str):
        log(f"{date_str} 稍早已判定今天沒有節目，這一棒不再探詢。")
        work_completion.record_completion('transcript', date_str, status='no_video')
        return 0

    no_show_at = at_taipei(target, NO_SHOW_AFTER)
    # 前一集已明講請假時，11:05 仍查一次影片；若沒有便結束這一棒。
    # 後面的 cron 各查一次，避免臨時開播漏抓；最後確認時間才正式記「今日無直播」。
    planned = ""
    if not args.force:
        try:
            planned = prior_show_notice(ss, target)
        except Exception as e:
            log(f"前一集請假公告讀取失敗，維持一般輪詢：{e}")
    seen = {}
    round_no = 0
    try:
        while True:
            round_no += 1
            log("")
            log(f"─── 第 {round_no} 次探詢 ───")
            seen.clear()  # 上一輪未出片不能作為本輪 API 失敗時的停播證據。
            try:
                if tick(ss, target, args.force, seen=seen):
                    log("逐字稿已寫進試算表。後面的潤飾與擷取由 pipeline.py 接手。")
                    return 0
            except NotReadyYet as e:
                log(f"還沒好：{e}")

            # 節目時間已經過了，頻道上卻連一支今天的影片都沒有
            # ——不是排定中、不是直播中、也不是已結束。那就是今天沒有節目。
            # 前一交易日原文若已明講請假，前面只會降低探詢頻率；
            # 正式「今日無直播」仍須在這裡用當日頻道結果確認。
            if (not args.force and seen.get("absence_verified") is True
                    and datetime.now(TAIPEI) >= no_show_at):
                log(f"已過 {NO_SHOW_AFTER}，核對 uploads、直播、預告及回放後，未找到今日公開節目。")
                log("判定今天沒有節目，停止今天的自動取稿。")
                write_status_log(ss, NO_SHOW_KIND,
                                 (planned + "。" if planned else "")
                                 + f"{date_str} 探詢 {round_no} 次，核對 uploads、直播、預告及回放，"
                                 f"未找到今日公開節目；已停止今天的自動取稿。"
                                 f"（休市日由 why_closed 另外擋掉，這是有開盤但沒有節目）")
                work_completion.record_completion('transcript', date_str, status='no_video')
                return 0

            if planned and seen.get("video") is False and not args.force:
                log("前一集原文已預告停播，當前仍無影片；本棒停止密集輪詢，下一排程再查一次。")
                if not already_marked_status(ss, date_str, PLANNED_NO_SHOW_KIND):
                    write_status_log(ss, PLANNED_NO_SHOW_KIND,
                                     f"{planned}。{datetime.now(TAIPEI):%H:%M} 已查當日頻道無影片，"
                                     f"停止密集輪詢，{NO_SHOW_AFTER} 再確認。")
                return 0

            if args.once:
                log("單次模式，不等下一輪。")
                return 0

            now = datetime.now(TAIPEI)
            delay = next_poll_delay(target, now, seen)
            spent = time.monotonic() - RUN_STARTED
            if not args.force and now + timedelta(seconds=delay) > until:
                log(f"下一輪會超過 {POLL_UNTIL}，本次收工。")
                break
            if spent + delay > TIME_BUDGET:
                log(f"已跑 {spent / 60:.1f} 分鐘，接近 {TIME_BUDGET / 60:.0f} 分鐘預算，"
                    f"本次收工，交給下一次排程接力。")
                break
            log(f"等 {delay} 秒再敲一次。")
            time.sleep(delay)

        write_status_log(ss, "逐字稿等待中", f"{date_str} 敲了 {round_no} 次仍未取得")
        return 0

    except Done as e:
        log(e.reason)
        return e.code
    except AuthenticationConflict as e:
        log(f"::error::{e}")
        write_status_log(ss, "轉錄認證衝突", f"{date_str} {str(e)[:300]}；已完成片段保留")
        return 1
    except QuotaExhausted as e:
        log("")
        log(f"::error::Gemini 額度用完：{e}")
        log("重試沒有用。三個選項：")
        log("  1. 等額度重置（免費方案每日額度在太平洋時間午夜重置，約台灣下午 3～4 點）")
        log("  2. 到 https://aistudio.google.com/apikey 用別的 Google 帳號再建一把，"
            "以逗號接在 GEMINI_API_KEY 後面")
        log("  3. 設 GEMINI_FALLBACK_MODEL 換一個模型繼續（額度每個模型分開算）")
        write_status_log(ss, "Gemini額度用完", str(e)[:400])
        return 2


def cmd_manual(args) -> int:
    """手動輸入。寫進去之後自動化就不會再碰這一天。"""
    target = args.date or datetime.now(TAIPEI).date()
    date_str = target.strftime("%Y/%m/%d")

    if args.file:
        with open(args.file, encoding="utf-8") as f:
            text = f.read()
    elif args.text:
        text = args.text
    else:
        log("從標準輸入讀取逐字稿，貼完按 Ctrl+Z（Windows）或 Ctrl+D（Mac/Linux）結束：")
        text = sys.stdin.read()

    text = (text or "").strip()
    if len(text) < MIN_TRANSCRIPT:
        log(f"只讀到 {len(text)} 字，低於 {MIN_TRANSCRIPT} 字門檻，不寫入。"
            f"請確認貼上的是完整的一份。")
        return 1

    ss = open_sheets()
    video = {"id": args.video_id or "", "title": args.title or ""}
    if not video["id"]:
        found = None
        try:
            found = find_video(target)
        except Exception as e:
            log(f"（對影片失敗，改用人工編號：{e}）")
        if found:
            video = {"id": found.id, "title": found.title}
            log(f"對到影片：{found.title}")
        else:
            # 前綴與 Apps Script 的 MANUAL_ENTRY_PREFIX 一致，
            # 下游靠這個前綴認出「這一列不准被排程清掉」。
            video = {"id": "MANUALENTRY-" + target.strftime("%Y%m%d"),
                     "title": args.title or f"{date_str} 人工補登"}

    save_transcript(ss, video, date_str, text, SRC_MANUAL)
    write_status_log(ss, "逐字稿手動輸入", f"{date_str} {len(text)} 字")
    log(f"{date_str} 已標記為「{SRC_MANUAL}」。自動抓取從現在起不會再碰這一天。")
    return 0


def cmd_hold(args) -> int:
    """宣告「今天我自己貼」。還沒貼，但先把自動化擋掉。"""
    target = args.date or datetime.now(TAIPEI).date()
    date_str = target.strftime("%Y/%m/%d")
    ss = open_sheets()
    ws, header, idx, row = read_state(ss, "", date_str)

    if args.release:
        if idx is None:
            log(f"{date_str} 在「{VIDEO_SHEET}」沒有對應的列，沒有東西要解除。")
            return 0
        if source_of(row) == SRC_MANUAL and str(row.get(COL_RAW) or "").strip():
            log(f"{date_str} 已經有手動輸入的逐字稿，解除保留不會讓自動化覆蓋它。"
                f"真要重抓請先自己清掉第 {idx} 列的「{COL_RAW}」與「{COL_SOURCE}」。")
            return 1
        a1 = col_a1(header, COL_SOURCE, idx)
        if a1:
            sheets_retry(ws.update, range_name=a1, values=[[""]], value_input_option="RAW")
        log(f"{date_str} 的手動保留已解除，自動抓取恢復。")
        return 0

    if idx is None:
        sheets_retry(ws.append_row,
                     [{COL_DATE: date_str, COL_STATUS: "等待人工貼稿",
                       COL_SOURCE: SRC_HOLD}.get(h, "") for h in header],
                     value_input_option="RAW", table_range="A1")
        log(f"{date_str} 已新增一列並標記「{SRC_HOLD}」。")
    else:
        a1 = col_a1(header, COL_SOURCE, idx)
        if not a1:
            log(f"「{VIDEO_SHEET}」沒有「{COL_SOURCE}」欄，無法標記。")
            return 1
        sheets_retry(ws.update, range_name=a1, values=[[SRC_HOLD]], value_input_option="RAW")
        log(f"{date_str} 第 {idx} 列已標記「{SRC_HOLD}」。")
    log("自動抓取從現在起不會碰這一天，直到你用 manual 貼稿或 hold --release 解除。")
    return 0


def cmd_status(args) -> int:
    target = args.date or datetime.now(TAIPEI).date()
    date_str = target.strftime("%Y/%m/%d")
    ss = open_sheets()
    ws, header, idx, row = read_state(ss, "", date_str)
    raw = str(row.get(COL_RAW) or "")
    src = source_of(row)

    log(f"日期　　　{date_str}（{'平日' if target.weekday() < 5 else '週末'}）")
    log(f"試算表　　{'第 ' + str(idx) + ' 列' if idx else '尚無對應的列'}")
    log(f"影片ID　　{row.get(COL_ID) or '（空）'}")
    log(f"標題　　　{row.get(COL_TITLE) or '（空）'}")
    log(f"逐字稿　　{len(raw)} 字" + (f"　SHA256={sha256(raw)}" if raw else ""))
    log(f"來源　　　{src or '（未標記）'}")
    log(f"修飾稿　　{len(str(row.get(COL_POLISHED) or ''))} 字")
    log(f"更新時間　{row.get(COL_UPDATED) or '（空）'}")
    log("")
    if src in (SRC_MANUAL, SRC_HOLD):
        log(f"→ 自動化對這一天停手（來源是「{src}」，手動優先）。")
    elif len(raw) >= MIN_TRANSCRIPT:
        log("→ 已經有稿，自動化不重抓。")
    else:
        log(f"→ 自動化會在平日 {POLL_START}～{POLL_UNTIL} 每 {POLL_INTERVAL} 秒探詢一次。")

    log("")
    try:
        v = find_video(target)
        if not v:
            log("頻道　　　這一天還沒有符合的影片")
        else:
            now = datetime.now(TAIPEI)
            log(f"頻道　　　{v.title}")
            log(f"　　　　　{v.url}")
            log(f"片長　　　{hms(v.duration_sec)}"
                + (f"　約需 {max(1, len(plan_segments(v.duration_sec, max(SEGMENT_MINUTES, 5) * 60)))} 段"
                   if v.duration_sec else ""))
            log(f"回放狀態　{v.status_text(now)}")
    except Exception as e:
        log(f"頻道　　　查詢失敗：{e}")

    log("")
    keys = gemini_keys()
    log(f"Gemini　　金鑰 {len(keys)} 把　模型 {GEMINI_MODEL}"
        + (f"　備援 {GEMINI_FALLBACK_MODEL}" if GEMINI_FALLBACK_MODEL else ""))
    if not keys:
        log("　　　　　::warning::沒有 GEMINI_API_KEY，自動抓取跑不起來。")
    return 0


def _list_models(tr):
    """列出這把金鑰實際看得到的模型。

    設 GEMINI_FALLBACK_MODEL 時最怕的是填一個不存在的名字：API 回 404，
    而 404 是不重試的硬失敗，備援反而變成必定失敗的一步。
    所以 check 順便把真正可用的清單印出來，照著挑就不會填錯。
    """
    try:
        models = tr.clients[0].models.list()
    except Exception as e:
        log(f"（列不出模型清單，不影響上面的檢查：{type(e).__name__}: {str(e)[:120]}）")
        return
    names = []
    for m in models:
        name = str(getattr(m, "name", "") or "").replace("models/", "")
        if name:
            names.append(name)
    gen = sorted(n for n in names if "embedding" not in n and "aqa" not in n)
    if not gen:
        return
    log(f"這把金鑰可用的模型（{len(gen)} 個）：")
    for n in gen:
        mark = ""
        if n == GEMINI_MODEL:
            mark = "　← 目前主模型"
        elif n in GEMINI_FALLBACK_MODELS:
            mark = "　← 目前備援"
        log(f"  {n}{mark}")
    if not GEMINI_FALLBACK_MODELS:
        log("")
        log("目前沒有設備援模型。從上面挑一個與主模型不同的，設成 GEMINI_FALLBACK_MODEL，")
        log("主模型忙不過來或額度用完時就有退路（額度是每個模型分開算的）。")


def cmd_check(args) -> int:
    """確認 Gemini 金鑰與模型現在可用。只送一個極小的文字請求，幾乎不花額度。"""
    keys = gemini_keys()
    if not keys:
        log("::error::沒有 GEMINI_API_KEY。")
        log("到 https://aistudio.google.com/apikey 建一把（用個人 Gmail，"
            "學校帳號常被管理員擋）。")
        log("多把金鑰可以用逗號分隔，或用 GEMINI_API_KEY_2、GEMINI_API_KEY_3 追加。")
        return 1

    log(f"金鑰 {len(keys)} 把　模型 {GEMINI_MODEL}"
        + (f"　備援 {GEMINI_FALLBACK_MODEL}" if GEMINI_FALLBACK_MODEL else ""))
    log("")
    tr = Transcriber(keys, probe=True)
    bad = 0
    for model_index in range(len(tr.models)):
        tr.model_index = model_index
        log(f"模型 {tr.model}")
        for i in range(len(keys)):
            tr.healthy_until.pop((i, tr.model), None)
            try:
                ok, why, _ = tr._probe(i)
            except Exception as e:
                ok, why = False, f"{type(e).__name__}: {str(e)[:150]}"
            log(f"  金鑰 #{i + 1}　{'可用' if ok else '不可用　' + why}")
            if not ok:
                bad += 1
    log("")
    _list_models(tr)
    log("")
    if bad == 0:
        log("全部可用。")
        return 0
    if bad >= len(keys) * len(tr.models):
        log("::error::沒有任何一組可用，自動抓取一定會失敗。")
        return 1
    log("::warning::有部分不可用，仍可運作（程式會自動跳過不可用的那幾把）。")
    return 0


def parse_date(s: str) -> date:
    s = (s or "").strip()
    if s.lower() in ("today", "今天", ""):
        return datetime.now(TAIPEI).date()
    m = re.match(r"^(\d{4})[/-](\d{1,2})[/-](\d{1,2})$", s)
    if not m:
        raise argparse.ArgumentTypeError(f"日期要寫成 YYYY/MM/DD，收到「{s}」")
    return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))


def build_parser():
    p = argparse.ArgumentParser(
        prog="transcript.py",
        description="每日逐字稿抓取：Gemini 直接聽 YouTube，手動優先，結果寫進雲端試算表。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
範例
  python transcript.py auto                         今天，照排程規則跑（預設）
  python transcript.py auto --once                  只敲一次就走，不等下一輪
  python transcript.py auto --date 2026/09/18 --force
                                                    指定日期、無視平日與時段限制
  python transcript.py manual --file 稿.txt          手動貼稿，之後自動化不再碰這天
  python transcript.py hold                         先擋住今天的自動化，稍後自己貼
  python transcript.py hold --release                解除上面的保留
  python transcript.py status                       看今天目前是什麼狀態
  python transcript.py check                        Gemini 金鑰與模型現在可用嗎

需要的環境變數
  GEMINI_API_KEY                必要。可逗號分隔多把，或用 GEMINI_API_KEY_2、_3 追加
  YOUTUBE_API_KEY               必要。要靠它判斷回放處理好了沒
  SPREADSHEET_ID                必要
  GOOGLE_SHEETS_SERVICE_ACCOUNT 服務帳號 JSON（或其 base64）；跑在 GCP 上可省略改用 ADC
""")
    sub = p.add_subparsers(dest="cmd")

    a = sub.add_parser("auto", help="自動抓取（預設）")
    a.add_argument("--date", type=parse_date, help="目標日期 YYYY/MM/DD，預設今天")
    a.add_argument("--once", action="store_true", help="只敲一次，不進輪詢迴圈")
    a.add_argument("--force", action="store_true",
                   help="無視平日／時段／回放就緒的限制，硬跑")
    a.set_defaults(func=cmd_auto)

    m = sub.add_parser("manual", help="手動輸入逐字稿（寫入後自動化停手）")
    m.add_argument("--date", type=parse_date, help="目標日期 YYYY/MM/DD，預設今天")
    m.add_argument("--file", help="從檔案讀（UTF-8）")
    m.add_argument("--text", help="直接把整份逐字稿當參數傳（短稿測試用）")
    m.add_argument("--video-id", default="", help="指定影片ID，不給就自動對")
    m.add_argument("--title", default="", help="指定標題，不給就自動對")
    m.set_defaults(func=cmd_manual)

    h = sub.add_parser("hold", help="標記為手動保留，先擋住自動化")
    h.add_argument("--date", type=parse_date, help="目標日期 YYYY/MM/DD，預設今天")
    h.add_argument("--release", action="store_true", help="改為解除保留")
    h.set_defaults(func=cmd_hold)

    s = sub.add_parser("status", help="看某一天目前的狀態")
    s.add_argument("--date", type=parse_date, help="目標日期 YYYY/MM/DD，預設今天")
    s.set_defaults(func=cmd_status)

    lv = sub.add_parser("leave", help="某一天是不是主持人預告的請假日（唯讀）")
    lv.add_argument("--date", type=parse_date, help="目標日期 YYYY/MM/DD，預設今天")
    lv.set_defaults(func=cmd_leave)

    c = sub.add_parser("check", help="確認 Gemini 金鑰與模型可用")
    c.set_defaults(func=cmd_check)
    return p


def main(argv=None) -> int:
    parser = build_parser()
    argv = list(argv if argv is not None else sys.argv[1:])
    # 不給子指令時預設 auto，這樣排程只要寫 `python transcript.py` 就好。
    # -h/--help 例外：那要看的是總覽，不是 auto 那一支的說明。
    if not argv or (argv[0].startswith("-") and argv[0] not in ("-h", "--help")):
        argv = ["auto"] + argv
    args = parser.parse_args(argv)
    for name in ("date", "once", "force"):
        if not hasattr(args, name):
            setattr(args, name, None)
    try:
        return args.func(args)
    except SystemExit:
        raise
    except KeyboardInterrupt:
        log("使用者中斷。")
        return 1
    except Exception as e:
        log(f"::error::執行失敗：{type(e).__name__}: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
