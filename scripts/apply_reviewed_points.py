"""發布明確核對的文章重點，保留個股列與寄送狀態。"""
from delivery_guard import delivery_problems, delivery_snapshot  # noqa: E402  2026/11/13 共用的沒有重寄核對
from backup_archive import backup_tables
import argparse
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline'))
sys.path.insert(0, str(ROOT / 'scripts' / 'daily_review'))
import common  # noqa: F401,E402  雲端金鑰 Base64 先還原（2026/11/10）
import pipeline as pl

RECEIPT = '章節修正:'


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()

def source_quote(raw, quote):
    positions = [i for i, ch in enumerate(raw) if not ch.isspace()]
    compact = ''.join(raw[i] for i in positions)
    needle = ''.join(quote.split())
    at = compact.find(needle)
    if at < 0 or len(needle) < 6:
        # 和發布關卡相同：只容許空白／標點差異，寫入仍使用原稿的實際字串。
        normalized, offsets = [], []
        for index, ch in enumerate(raw):
            unit = pl._ev_norm(ch)
            normalized.extend(unit)
            offsets.extend([index] * len(unit))
        wanted = pl._ev_norm(quote)
        start = ''.join(normalized).find(wanted)
        if len(wanted) < 6 or start < 0:
            raise ValueError('核對引句不在原稿：' + quote)
        return raw[offsets[start]:offsets[start + len(wanted) - 1] + 1]
    return raw[positions[at]:positions[at + len(needle) - 1] + 1]

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--date', required=True)
    args = parser.parse_args()
    day = pl.norm_date(args.date)
    # 來源核對後的書面內容不是分類答案檔。
    # 使用獨立修正計畫，避免把今天的代理草稿注入成金標。
    plan_path = ROOT / 'scripts/repairs' / (day.replace('/', '-') + '-points-review.json')
    plan = json.loads(plan_path.read_text(encoding='utf-8')) if plan_path.exists() else None
    if plan and plan.get('date') != day:
        raise SystemExit('章節修正計畫日期不一致')
    reviewed = (plan or json.loads((ROOT / 'scripts/golden' / (day.replace('/', '-') + '.json')).read_text(encoding='utf-8'))).get('public_points_review')
    if not reviewed:
        raise SystemExit('該日沒有人工逐句核對的章節修正；未寫入')
    book = pl.open_sheets()
    source = {}
    raw, _ = pl.existing_transcript(book, '', day, snapshot=source)
    if plan and source.get('video_id') != plan.get('video_id'):
        raise SystemExit('章節修正計畫影片不一致')
    if hashlib.sha256(raw.encode()).hexdigest() != reviewed['sha256']:
        raise SystemExit('原稿指紋已變；須重新核對，未寫入')
    points = []
    for item in reviewed['points']:
        point = dict(item)
        point['evidence'] = [source_quote(raw, q) for q in point.pop('quotes')]
        point.update(_evidence_verified=True, _manual_public_review=True)
        points.append(point)
    signals = {'market': points}
    points[0].update(headline=reviewed['headline'], _headline_checked=True)
    hard, _ = pl.print_quality_overview(signals, raw)
    if hard:
        raise SystemExit('人工章節仍不通過品質核對：' + '；'.join(hard))
    names = {w.title for w in book.worksheets()}
    ledgers = [n for n in ('寄送帳本', 'LINE 寄送帳本') if n in names]
    before = delivery_snapshot(book, day, pl._daily_article_status)  # 2026/11/13：只核對當天整理信有沒有重寄
    # 2026/11/10：個股兩張表只要原有各列不變即可，簡訊解析在表尾補新列不算本程式造成的變動。
    rows_before = {n: book.worksheet(n).get_all_values() for n in ('操作紀錄', '會員持股')}
    sent = pl._daily_article_status(book, day)
    stamp = datetime.now(pl.TAIPEI).strftime('%m%d_%H%M%S')
    backup_tables(pl,book,('逐字稿判讀稽核','每日推播內容'),day=day)
    fresh = {}
    latest, _ = pl.existing_transcript(book, source['video_id'], day, snapshot=fresh)
    if hashlib.sha256(latest.encode()).hexdigest() != reviewed['sha256']:
        raise SystemExit('備份期間原稿改變，未寫入章節修正')
    # 新增證據批次，不覆寫原始模型稽核。
    pl.save_evidence_audit(book, source['video_id'], day, raw, signals)
    pl.commit_evidence_manifest(book, source['video_id'], day, raw)
    result = pl.maybe_refresh_site(force=True, only=['smsmail'], date_str=day) or {}
    if not result.get('ok'):
        raise RuntimeError('章節已保存，郵件查詢尚需接續刷新；未寄送')
    from apply_source_review import prefix_unchanged
    problems = delivery_problems(book, before, pl._daily_article_status)
    if problems:
        raise RuntimeError('當天整理信疑似重寄，須核對：' + '；'.join(problems[:3]))
    if not all(prefix_unchanged(v, book.worksheet(n).get_all_values()) for n, v in rows_before.items()):
        raise RuntimeError('同期個股資料變動，須讀回核對；本程式未更改分類或寄送')
    if plan:
        # 2026/11/10：留收據；同一天再推時，工作流程據此判斷這份計畫是否真的套用過
        # （以前只看 git 差異，前一輪失敗的計畫也被當成已套用而跳過）。
        now = datetime.now(pl.TAIPEI).strftime('%Y/%m/%d %H:%M:%S')
        meta = json.dumps({'receipt': RECEIPT + digest(plan), 'date': day}, ensure_ascii=False)
        book.worksheet('修正建議').append_row([now, day, '章節修正', '每日推播內容', '', '', meta, '已套用', now],
                                           value_input_option='RAW')
    print('人工章節核對及網站刷新完成；原稿、個股列與寄送帳本不變，未呼叫模型或寄送')

if __name__ == '__main__':
    main()
