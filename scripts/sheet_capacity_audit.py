"""Read-only capacity inventory. Never exports cell values, workbook IDs or people data."""
import base64
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path


def forecast(current, previous):
    result = {}
    elapsed = (datetime.fromisoformat(current['at']) - datetime.fromisoformat(previous['at'])).total_seconds() / 86400
    for name, field in [('main', 'allocatedCells'), ('backup', 'cells')]:
        now, before = current.get(name, {}), previous.get(name, {})
        if now.get(field) is None or before.get(field) is None:
            continue
        delta = now[field] - before[field]
        rate = delta / elapsed if elapsed > 0 else 0
        remaining = max(0, 10_000_000 - now[field])
        result[name] = {'sampleDays': round(elapsed, 4), 'netGrowthCells': delta,
                        'cellsPerDay': round(rate, 2),
                        'daysToProjectRotationThreshold': round(remaining / rate, 2) if rate > 0 and elapsed >= 1 else None,
                        'daysToPublishedCellLimit': round(max(0, 20_000_000 - now[field]) / rate, 2) if rate > 0 and elapsed >= 1 else None,
                        'status': 'measured' if elapsed >= 1 and rate > 0 else 'insufficient-positive-daily-history'}
    return result


TRANSIENT_STATUS = {429, 500, 502, 503, 504}


def with_retry(call, *args, sleep=time.sleep, waits=(15, 45, 90), **kwargs):
    """2026/12/08：開主表遇 Google「[500]: Internal error encountered」整個工作失敗。
    伺服器端 5xx、429 與連線錯誤是暫時的：等 15／45／90 秒重試，最多 4 次；其他錯誤照舊直接拋出。"""
    import requests
    for i in range(len(waits) + 1):
        try:
            return call(*args, **kwargs)
        except Exception as e:  # gspread.APIError 或 requests 連線錯誤
            code = getattr(getattr(e, 'response', None), 'status_code', None)
            transient = code in TRANSIENT_STATUS or isinstance(e, (requests.ConnectionError, requests.Timeout))
            if not transient or i == len(waits):
                raise
            print(f'Google 暫時錯誤（{code or type(e).__name__}），{waits[i]} 秒後第 {i + 2} 次嘗試', flush=True)
            sleep(waits[i])


# 2026/12/09：套用前的獨立備份每次整張複製這幾張表；備份檔被「Document is too large」擋下時，格數只有 466 萬，
# 卡住的是內容量。這裡只讀、只回報數字（列數、非空格數、字元數、最大一格），不輸出任何內容。
BACKUP_SOURCES = ('操作紀錄', '會員持股', '每日推播內容', '會員簡訊', '持股追蹤', '逐字稿判讀稽核', '影片清單')


def content_weight(rows):
    """純函式：一張表的值（二維陣列）→ 數字摘要。"""
    cells = [str(v) for row in rows for v in row if str(v) != '']
    sizes = [len(c) for c in cells]
    by_col = {}
    for row in rows[1:]:
        for i, v in enumerate(row):
            by_col[i] = by_col.get(i, 0) + len(str(v))
    head = rows[0] if rows else []
    top = sorted(by_col.items(), key=lambda x: -x[1])[:3]
    return {'rows': len(rows), 'nonEmptyCells': len(cells), 'chars': sum(sizes), 'maxCellChars': max(sizes) if sizes else 0,
            'utf8Bytes': sum(len(c.encode('utf-8')) for c in cells),
            'heaviestColumns': [{'column': str(head[i]) if i < len(head) else str(i), 'chars': n} for i, n in top]}


def backup_copies(plan):
    """純函式：備份清理預覽的分頁名稱（備份_<時間>_<原分頁>）→ 每張原分頁有幾份可清的複本。"""
    import re as _re
    out = {}
    for d in plan or []:
        name = _re.sub(r'^(?:備份|持股備份)_[0-9T:_-]+_', '', str(d.get('name', '')))
        out[name] = out.get(name, 0) + 1
    return dict(sorted(out.items(), key=lambda x: -x[1]))


def inventory(book):
    meta = book.fetch_sheet_metadata()
    tabs = []
    for sheet in meta['sheets']:
        p = sheet['properties']
        grid = p.get('gridProperties', {})
        tabs.append({'name': p['title'], 'rows': grid.get('rowCount', 0),
                     'columns': grid.get('columnCount', 0),
                     'cells': grid.get('rowCount', 0) * grid.get('columnCount', 0)})
    cells = sum(t['cells'] for t in tabs)
    return {'allocatedCells': cells, 'publishedCellLimit': 20_000_000,
            'projectRotationThreshold': 10_000_000,
            'remainingCellsToProjectThreshold': max(0, 10_000_000 - cells),
            'publishedCellUtilization': round(cells / 20_000_000, 6),
            'tabs': sorted(tabs, key=lambda x: x['cells'], reverse=True)}


def main():
    import gspread
    raw = os.environ['GOOGLE_SHEETS_SERVICE_ACCOUNT'].strip()
    if not raw.startswith('{'):
        raw = base64.b64decode(raw + '=' * (-len(raw) % 4)).decode()
    client = gspread.service_account_from_dict(json.loads(raw))
    # 2026/11/25 分卷：盤點目前使用中的一卷（查不到就是 SPREADSHEET_ID）
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from pipeline import main_volumes
    book = with_retry(client.open_by_key, main_volumes.active_id(os.environ['SPREADSHEET_ID'], json.loads(raw).get('client_email', '')))
    report = {'at': datetime.now(timezone.utc).isoformat(), 'main': with_retry(inventory, book)}
    # One batch, date columns only. No visitor identifiers, messages or contact fields are read.
    ranges = ["'日K快取'!B2:B", "'小時K'!A2:A", "'盤中快照'!A2:A", "'使用紀錄'!A2:A"]
    started = time.perf_counter()
    batch = with_retry(book.values_batch_get, ranges)
    histograms = []
    for name, values in zip(['日K快取','小時K','盤中快照','使用紀錄'], batch.get('valueRanges', [])):
        counts = {}
        for row in values.get('values', []):
            match = re.search(r'(20\d{2})[-/](\d{1,2})[-/](\d{1,2})', str(row[0]) if row else '')
            if match:
                day = '%s-%02d-%02d' % (match[1], int(match[2]), int(match[3]))
                counts[day] = counts.get(day, 0) + 1
        histograms.append({'name': name, 'rowsByDate': dict(sorted(counts.items())[-7:])})
    report['main']['dateColumnReadSeconds'] = round(time.perf_counter() - started, 3)
    report['main']['recentRowCounts'] = histograms
    present = [t['name'] for t in report['main']['tabs'] if t['name'] in BACKUP_SOURCES]
    if present:
        full = with_retry(book.values_batch_get, ["'%s'" % n for n in present])
        report['main']['backupSourceWeight'] = {n: content_weight(v.get('values', [])) for n, v in zip(present, full.get('valueRanges', []))}
    from google.auth.transport.requests import AuthorizedSession
    drive = AuthorizedSession(client.http_client.auth)
    meta = drive.get('https://www.googleapis.com/drive/v3/files/' + os.environ['SPREADSHEET_ID'],
                     params={'fields': 'size,quotaBytesUsed', 'supportsAllDrives': 'true'}, timeout=60)
    payload = meta.json() if meta.ok else {}
    report['main']['driveSizeBytes'] = int(payload['size']) if payload.get('size') else None
    report['main']['driveQuotaBytesUsed'] = int(payload['quotaBytesUsed']) if payload.get('quotaBytesUsed') else None
    report['main']['driveSizeStatus'] = 'available' if payload.get('size') else 'not-reported' if meta.ok else 'metadata-unavailable'
    report['main']['publishedSizeLimitMB'] = 100
    # Main metadata is cheap; backup status reports only aggregate capacity and retention.
    import requests
    endpoint, key = os.environ.get('APPS_SCRIPT_URL'), os.environ.get('ADMIN_KEY')
    if endpoint and key:
        response = requests.get(endpoint, params={'action': 'backup-archive', 'key': key,
                                'op': 'status', 'source': os.environ['SPREADSHEET_ID']}, timeout=230)
        try:
            data = response.json()
            report['backup'] = {k: data.get(k) for k in
                                ('ok','configured','archived','cells','cellLimit','bytes','byteLimit','rotateBytes','rotateCells','prunable','prunableCells','oldest')}
            # 唯讀：清理預覽只列出會清哪些（不刪），用來數每張原分頁在備份檔裡有幾份
            preview = requests.get(endpoint, params={'action': 'backup-archive', 'key': key, 'op': 'prune-preview',
                                   'source': os.environ['SPREADSHEET_ID']}, timeout=230)
            try:
                plan = preview.json().get('plan') or []
                report['backup']['prunableCopiesBySource'] = backup_copies(plan)
            except ValueError:
                report['backup']['prunableCopiesBySource'] = 'non-json-response'
        except ValueError:
            report['backup'] = {'ok': False, 'reason': 'non-json-response', 'httpStatus': response.status_code}
    report['forecast'] = {'status': 'requires-two-timestamped-inventories',
                          'note': 'API latency cannot predict capacity exhaustion; measure cell and payload growth over time.'}
    previous = Path('previous-capacity-report.json')
    samples = []
    for sample in Path('.capacity-samples').glob('*.json'):
        doc = json.loads(sample.read_text(encoding='utf-8'))
        age = (datetime.fromisoformat(report['at']) - datetime.fromisoformat(doc['at'])).total_seconds()
        if age > 0:
            samples.append((age, doc))
    if samples:
        daily = sorted((x for x in samples if x[0] >= 86400), key=lambda x: x[0])
        baseline = daily[0][1] if daily else max(samples, key=lambda x: x[0])[1]
        previous.write_text(json.dumps(baseline), encoding='utf-8')
    if previous.exists():
        report['forecast'] = forecast(report, json.loads(previous.read_text(encoding='utf-8')))
    # A cell forecast does not cover Google's separate document-size edit restriction.
    report['limitsNote'] = 'Google publishes 20M cells or 100MB; project rotation stays conservative at 10M cells. Drive sizes may not equal the internal Sheets document-size calculation.'
    Path('capacity-report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    for name, field in [('main', 'allocatedCells'), ('backup', 'cells')]:
        value = report.get(name, {}).get(field)
        if value is not None and value >= 8_000_000:
            print(f'::warning::{name} spreadsheet allocated cells: {value:,}; prepare a new archive before writing.')
    print(json.dumps(report, ensure_ascii=False))


if __name__ == '__main__':
    main()
