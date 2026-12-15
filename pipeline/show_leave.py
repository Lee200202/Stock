"""主持人在節目裡預告請假的日子（2026/12/15 管理者）：只讀原稿、不呼叫模型。

12/15 他說「禮拜三、禮拜四、禮拜五我要請假三天」「我們下一次會見面的時間，是下禮拜一」，
舊判斷只認「明天我請假」，而且只看前一個交易日，三天都認不出來。

這裡只產生「預告」。當天仍要用 YouTube 查一次，真的沒有影片才算停播；臨時開播照常處理。
"""
from __future__ import annotations

from datetime import date, timedelta
import re

try:
    from market_holidays import is_trading_day
except ImportError:
    from pipeline.market_holidays import is_trading_day

_DAY = {'一': 0, '二': 1, '三': 2, '四': 3, '五': 4}
_NUM = {'一': 1, '二': 2, '兩': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8, '九': 9, '十': 10}
_WEEK = r'(?:禮拜|星期|週|周)'
# 「請假」本身就夠明確；「放假／休息／休假」要緊接在「我」後面，而且不是「好好休息一下」「放假前一天」這種話
# （歷史回放：9/18「我也要好好休息一下，下禮拜一再見」、10/7「我明天放假前一天」、10/13「我們放假放三天」都不是請假）。
_LEAVE = (r'(?:請假|(?<=我)(?:明天|後天|要|會|想|得|就|先|、|，){0,4}(?:放假(?!前|放|的)|休假(?!前)|休息(?=[一二兩三四五六七八九十0-9]+天)))')
_OFF_AIR = r'(?:不直播|不播|不上節目|沒有直播|沒有節目|不能.{0,4}直播|看不到我|沒有上節目)'
# 講的是市場、公司或別人放假，不是他自己不開節目
_NOT_HOST = re.compile(r'(?:股市|台股|美股|市場|交易所|證交所|外資|投信|法人|銀行|他們|你們|人家|員工|會員|學校|國慶|連假|過年|春節|端午|中秋|清明)'
                       r'[^，。！？]{0,6}$')
_IF = re.compile(r'(?:如果|假如|假設|要是|萬一|除非|難道)[^，。！？]{0,12}$')
_PAST = re.compile(r'(?:昨天|前天|上禮拜|上星期|上週|上周|上次|之前|那時候|去年)[^。！？]{0,12}$')
MAX_DAYS = 10


def _sentences(text):
    flat = re.sub(r'\s+', '', str(text or ''))
    return [s for s in re.split(r'(?<=[。！？!?])', flat) if s]


def _next_trading(day):
    day += timedelta(days=1)
    while not is_trading_day(day):
        day += timedelta(days=1)
    return day


def _weekday_dates(span, spoken):
    """句子裡點名的「下禮拜X／禮拜X」→ 節目日之後最近的那一天。"""
    out, next_week = [], False
    for m in re.finditer(r'(下(?:個)?)?' + _WEEK + r'([一二三四五])|、([一二三四五])(?=[、，到我要])', span):
        if m.group(3) and not out:
            continue
        if not m.group(3):
            next_week = bool(m.group(1))
        target = _DAY[m.group(2) or m.group(3)]
        monday = spoken - timedelta(days=spoken.weekday())
        day = monday + timedelta(days=target + (7 if next_week else 0))
        if day <= spoken:
            day += timedelta(days=7)
        out.append(day)
    rng = re.search(r'(下(?:個)?)?' + _WEEK + r'([一二三四五])(?:到|至)(?:下(?:個)?)?' + _WEEK + r'?([一二三四五])', span)
    if rng and len(out) >= 1:
        a, b = out[0], out[-1]
        if a < b <= a + timedelta(days=MAX_DAYS):
            out = [a + timedelta(days=i) for i in range((b - a).days + 1)]
    return sorted(set(out))


def _cue(sentence, cue):
    """這一句真的是主持人說自己不開節目，不是問句、假設、過去式或別人放假。"""
    for m in re.finditer(cue, sentence):
        before = sentence[:m.start()]
        after = sentence[m.end():m.end() + 6]
        if _NOT_HOST.search(before) or _IF.search(before) or _PAST.search(before):
            continue
        if re.match(r'(?:嗎|呢|？|\?|的時候|日)', after) or re.search(r'(?:不|沒有|沒|別|不用|不要|不會)$', before):
            continue
        yield m


def announced(text, spoken: date):
    """回傳 {'dates': [日期…], 'quote': 原句, 'resume': 恢復日或 None}；沒有預告回 None。"""
    sents = _sentences(text)
    for i, s in enumerate(sents):
        for cue, strong in ((_LEAVE, False), (_OFF_AIR, True)):
            for m in _cue(s, cue):
                near = s[max(0, m.start() - 60):m.end() + 60]
                # 「下禮拜一再見」是恢復日，不是請假日
                near = re.sub(r'[^，。！？]{0,14}(?:再見|見面|恢復|回來)[^，。！？]{0,10}', '', near)
                host = strong or '請假' not in m.group(0) or bool(
                    re.search(r'我|跟(?:你們|大家)', s[max(0, m.start() - 30):m.start()]))
                if not host:
                    continue
                dates = _weekday_dates(near, spoken)
                count = re.search(r'(?:請假|放假|休假|休息)([一二兩三四五六七八九十]|\d{1,2})天', near)
                n = (int(count.group(1)) if count.group(1).isdigit() else _NUM[count.group(1)]) if count else 0
                if not dates and re.search(r'明天|明後天|明、後天', near):
                    dates = [_next_trading(spoken)]
                    if re.search(r'明後天|明、後天', near):
                        dates.append(_next_trading(dates[0]))
                if not dates and n:
                    # 只說「請假三天」：同一段要有明天／接下來，才從下一個交易日起算
                    ctx = ''.join(sents[max(0, i - 2):i + 3])
                    if re.search(r'明天|接下來|未來|下次|下一次', ctx):
                        d = spoken
                        for _ in range(min(n, MAX_DAYS)):
                            d = _next_trading(d)
                            dates.append(d)
                dates = [d for d in dates if spoken < d <= spoken + timedelta(days=14) and is_trading_day(d)]
                if not dates:
                    continue
                if n and len(dates) == 1 and n > 1:
                    while len(dates) < min(n, MAX_DAYS):
                        dates.append(_next_trading(dates[-1]))
                resume = None
                for t in sents[i:i + 6]:
                    if re.search(r'(?:下次|下一次|再).{0,8}(?:見面|見|直播|上節目)', t):
                        r = [d for d in _weekday_dates(t, spoken) if d > max(dates)]
                        resume = r[0] if r else None
                        break
                return {'dates': dates, 'quote': s[:160], 'resume': resume}
    return None


def label(day: date) -> str:
    return f'{day:%m/%d}（{"一二三四五六日"[day.weekday()]}）'


def reason(day: date, spoken: date, found: dict) -> str:
    """給管理者看的一句話：今天沒有影片、依據哪一天的哪一句、何時恢復。"""
    days = '、'.join(label(d) for d in found['dates'])
    back = f'；預計 {label(found["resume"])} 恢復' if found.get('resume') else ''
    return f'{label(day)} 沒有影片：{label(spoken)} 的節目預告請假「{found["quote"]}」，請假日 {days}{back}'
