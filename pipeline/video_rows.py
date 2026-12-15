"""影片清單同一天有兩列時：用有原稿的那一列，空白的等待列刪掉（2026/12/15 管理者）。

12/15 每日流程 11:14 先寫了一列「等待中」，11:21 逐字稿另外新增一列；複核腳本只讀第一列，空等 22 分鐘。
刪除條件全部成立才刪，其他一律保留：
  - 同一天已有另一列帶完整原稿；
  - 這一列原始稿、修飾稿都是空的，也不是手動／手動保留；
  - 影片 ID 空白、是「今日無影片」記號，或已包含在有原稿那一列（影片ID＋來源別名）裡。
    同一天的另一支影片（直播中斷重開）還在等回放時，ID 不在裡面，所以不會被刪。
"""
from __future__ import annotations

from datetime import datetime, timedelta
import re

MIN_TEXT = 200


def _text(row, key):
    return str(row.get(key) or '').strip()


def _day(value):
    m = re.search(r'(20\d{2})[/\-.](\d{1,2})[/\-.](\d{1,2})', str(value or ''))
    return f'{int(m.group(1)):04d}/{int(m.group(2)):02d}/{int(m.group(3)):02d}' if m else ''


def filled(row):
    return len(_text(row, '原始逐字稿內容')) >= MIN_TEXT


def is_blank(row):
    return (not _text(row, '原始逐字稿內容') and not _text(row, '修飾後逐字稿內容')
            and _text(row, '逐字稿來源') not in ('手動', '手動保留')
            and not _text(row, '影片ID').startswith('MANUAL-'))


def blank_duplicates(rows, day):
    """純函式：rows 是 get_all_records 的結果（第一筆＝試算表第 2 列）；回傳要刪的列號，由下往上。"""
    same = [(i, r) for i, r in enumerate(rows, 2) if _day(r.get('發布日期')) == day]
    covered = set()
    for _, r in same:
        if filled(r):
            covered.add(_text(r, '影片ID'))
            covered.update(x.strip() for x in _text(r, '來源別名').split(','))
    if not any(filled(r) for _, r in same):
        return []
    covered.discard('')
    return [i for i, r in reversed(same) if is_blank(r)
            and (not _text(r, '影片ID') or _text(r, '影片ID').startswith('NO_VIDEO_') or _text(r, '影片ID') in covered)]


def recent_days(day, back=7):
    """day 與之前 back 天（yyyy/mm/dd）。每日流程順便清前幾天沒清到的。"""
    d = datetime.strptime(day, '%Y/%m/%d')
    return [(d - timedelta(days=n)).strftime('%Y/%m/%d') for n in range(back + 1)]


def drop_blank_duplicates(ws, days, retry=None):
    """刪掉空白等待列；刪之前再讀一次那一列，內容變了就不刪。任何失敗只印出來，不影響主流程。回傳刪了幾列。"""
    retry = retry or (lambda f, *a, **k: f(*a, **k))
    days, gone = [days] if isinstance(days, str) else list(days), 0
    try:
        rows = retry(ws.get_all_records)
        # 由下往上刪，前面算好的列號才不會跑掉
        for idx, day in sorted(((i, d) for d in days for i in blank_duplicates(rows, d)), reverse=True):
            head, now = retry(ws.row_values, 1), retry(ws.row_values, idx)
            row = dict(zip(head, now + [''] * (len(head) - len(now))))
            if _day(row.get('發布日期')) != day or not is_blank(row):
                print(f'影片清單第 {idx} 列剛被更新，保留不刪')
                continue
            retry(ws.delete_rows, idx)
            gone += 1
            print(f'影片清單：{day} 已有完整原稿，刪除同一支影片的空白等待列（原第 {idx} 列，狀態「{row.get("處理狀態") or "空白"}」）')
    except Exception as e:
        print(f'影片清單空白等待列這次沒清（{type(e).__name__}），讀取端仍會選有原稿的那一列')
    return gone
