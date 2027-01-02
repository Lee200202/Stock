"""發布已核對並綁定來源的修正計畫，不呼叫模型或通知。

計畫只用於修正，不是分類答案檔或自動別名。原子寫入包含收據，再次執行先核對最終狀態，只續跑刷新。簡訊與其他日期不在寫入範圍內；舊人工逐字稿列須逐項取得綁定日期的來源核對。"""
import argparse
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
LABEL = {'buy': '買入', 'sell': '賣出', 'holdings': '會員持股',
         'watch_watch': '觀望注意', 'watch_avoid': '觀望不碰'}
TABLES = ('操作紀錄', '會員持股')


def sha(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def digest(value):
    return sha(json.dumps(value, ensure_ascii=False, sort_keys=True))


def category(sheet, row):
    if sheet == '會員持股':
        return 'holdings'
    return next((k for k, v in LABEL.items() if v == row.get('方向')), None)


def normalize_day(value):
    return str(value or '').strip()[:10].replace('-', '/')


def reviewed_source(item, plan):
    source = item.get('previous_source_id', plan['video_id'])
    if source != plan['video_id']:
        # 舊手動逐字稿列的識別碼，可能與
        # 後來保存的影片不同。此處是明確的來源修復授權，
        # 不代表分類器可以覆蓋人工或簡訊列。
        if (source != 'MANUAL-' + plan['date'].replace('/', '') or
                item.get('reviewed_manual_source') is not True or
                not item.get('manual_source_review_reason')):
            raise ValueError('非本影片來源未經逐筆覆核')
    if source.upper().startswith(('CMONEY-', 'SMS-')):
        raise ValueError('此工具不修改通知列')
    return source


SELF_TRADE_TODAY = re.compile(r'(?:我|我們)(?:今天|今日|早上|早盤|剛剛|剛才)(?:已經|已|有)?(?:再|先)?(買|賣)')


MEMBER_TRADE = r'會員[，,]?(?:我們?|就|去|是|今天|今日|早上)?'


def member_trade_problems(item, review, want):
    """純函式：講者分開講「會員買哪一檔」和價位時（12/28 聖暉：「早上在下跌這一邊的時候…大額資金會員買聖輝」「現在跌回來700塊錢附近買進」），
    要有管理者逐檔裁示，而且成交句同時有今天的時段、會員、方向與講者念的股名；價位句要有同方向的動作。"""
    out = []
    spoken, trade = str(review.get('spoken_name') or ''), re.sub(r'\s', '', str(review.get('trade_quote') or ''))
    if not review.get('manager_ruling'):
        out.append('會員成交句與價位分開講時要附管理者的逐檔裁示 manager_ruling')
    if len(spoken) < 2 or not re.search(r'(?:今天|今日|早上|早盤)[^。！？!?]*' + MEMBER_TRADE + want + r'(?:進|入|出|掉|了)?(?:\d{4,6})?' + re.escape(spoken), trade):
        out.append('trade_quote 要是今天會員' + want + '「' + spoken + '」的同一句')
    if re.search(r'如果|假如|要是|昨天|前天|明天|準備|不要|沒有' + want, trade):
        out.append('trade_quote 不能有假設、否定或別的日子')
    if (review.get('trade_quote') or '') not in (item.get('quotes') or []):
        out.append('trade_quote 要列在 quotes（會逐字核對原稿）')
    return out


def reviewed_trade_problems(item, plan):
    """純函式：管理者明示核准補列的當日成交（trade_review）要全部成立，回傳問題清單。

    2026/11/06 管理者核准：11/05「我今天買世芯-KY，2,950塊」因同句前面無關的「如果」被當成假設句而漏列。
    只准新增（不改、不刪既有成交）；主體是講者本人、日期是影片當天；價位與買賣方向都要出自同一句本人今日成交的原句。"""
    review = item.get('trade_review') or {}
    out = []
    if item.get('action') != 'insert':
        out.append('補列成交只准新增')
    if review.get('actor_and_time_reviewed') is not True or not review.get('authorization'):
        out.append('補列成交要有主體與時間覆核，以及管理者授權')
    if review.get('event_date') != plan.get('date'):
        out.append('補列成交的日期要是影片當天')
    quote = str(review.get('price_quote') or '')
    flat = re.sub(r'[\s,，]', '', quote)
    m = SELF_TRADE_TODAY.search(flat)
    want = '買' if item.get('category') == 'buy' else '賣'
    if review.get('trade_quote'):
        out.extend(member_trade_problems(item, review, want))
        if want not in flat:
            out.append('price_quote 要有' + want + '的動作')
    elif not m or m.group(1) != want:
        out.append('price_quote 要是講者本人今天' + want + '的原句')
    price = re.sub(r'[,，\s]', '', str(review.get('price') or ''))
    if price == '未說明':
        # 只講約略價位（12/28 京元電子「我現在150幾買進」，當天最低 152.5）：硬填 150 會被追蹤表拿去找別天的成交，
        # 成本錯成 12/16 的 147.75。價位欄寫未說明、約略價位留在說明文字；僅限管理者逐檔裁示。
        if not review.get('manager_ruling') or not re.search(r'\d幾', flat):
            out.append('價位未說明只限管理者逐檔裁示，而且 price_quote 只講約略價位（例：150幾）')
    elif not re.fullmatch(r'\d+(?:\.\d+)?', price) or not re.search(r'(?<!\d)' + re.escape(price) + r'(?![\d幾])', flat):
        out.append('價位要出自 price_quote')
    if quote not in (item.get('quotes') or []):
        out.append('price_quote 要列在 quotes（會逐字核對原稿）')
    return out


from delivery_guard import resend_problems, status_regressed  # noqa: E402


def prefix_unchanged(before, now):
    """純函式：now 的前 len(before) 列與 before 相同（尾端空白正規化），只容許表尾新增列。"""
    width = len(before[0]) if before else 0
    canon = lambda rows: [list(r)[:width] + [''] * max(0, width - len(r)) for r in rows]
    return len(now) >= len(before) and canon(now[:len(before)]) == canon(before)


def plan_problems(plan):
    """純函式：計畫格式問題（不需連線）。2026/11/10：缺指紋以前要到套用時才報「指紋改變」，誤導又多推一輪。"""
    problems = []
    for item in plan.get('items', []):
        code = str(item.get('code') or '?')
        action = item.get('action')
        if action not in ('insert', 'update', 'delete'):
            problems.append(code + '：action 要是 insert／update／delete')
        if item.get('category') not in LABEL:
            problems.append(code + '：category 不認得')
        if action in ('update', 'delete') and not re.fullmatch(r'[0-9a-f]{64}', str(item.get('previous_note_sha256') or '')):
            problems.append(code + '：' + str(action) + ' 要有舊說明指紋 previous_note_sha256（64 位十六進位）')
        if action in ('insert', 'update') and not item.get('text'):
            problems.append(code + '：缺新說明 text')
    return problems


def make_changes(tables, plan, names):
    """純規劃器遇到重複列、來源或說明變動時停止寫入。"""
    problems = plan_problems(plan)
    if problems:
        raise ValueError('修正計畫格式不完整：' + '；'.join(problems))
    changes = []
    seen = set()
    for item in plan['items']:
        code, cat = item['code'], item['category']
        if cat not in LABEL or (code, cat) in seen:
            raise ValueError('無效或重複的分類：' + code)
        seen.add((code, cat))
        if item.get('action') != 'delete' and names.get(code) != item['name']:
            raise ValueError('官方名稱與代號不符：' + code)
        historical = item.get('historical_trade_review') or {}
        try:
            event_date = datetime.strptime(historical.get('event_date', ''), '%Y/%m/%d').strftime('%Y/%m/%d')
        except (ValueError, TypeError):
            event_date = ''
        historic_ok = (historical.get('actor_and_time_reviewed') is True and
                       bool(event_date) and event_date < plan['date'] and
                       event_date == historical.get('event_date'))
        trade_insert = cat in ('buy', 'sell') and bool(item.get('trade_review'))
        if trade_insert:
            problems = reviewed_trade_problems(item, plan)
            if problems:
                raise ValueError('補列成交不成立：' + '；'.join(problems))
        elif cat in ('buy', 'sell') and not (item.get('action') == 'delete' and historic_ok):
            raise ValueError('此修正工具不新增或更動成交事實；須另走交易覆核')
        old_cat = item.get('previous_category', cat)
        old_sheet = '會員持股' if old_cat == 'holdings' else '操作紀錄'
        new_sheet = '會員持股' if cat == 'holdings' else '操作紀錄'
        if old_sheet != new_sheet:
            raise ValueError('不允許跨表改動部位事實')
        head = tables[old_sheet][0]
        candidates = []
        # 跨來源比對公司身分與原分類；
        # 不得以新增影片列的方式繞過受保護資料列。
        for i, cells in enumerate(tables[old_sheet][1:], 2):
            row = dict(zip(head, cells))
            if (normalize_day(row.get('日期')) == plan['date'] and
                    str(row.get('代號', '')).strip() == code and
                    category(old_sheet, row) == old_cat):
                candidates.append((i, row))
        if item.get('action') == 'insert':
            if candidates:
                raise ValueError('新增身分已存在，須重新審核：' + code)
            row = {'日期': plan['date'], '股票名稱': item['name'], '代號': code,
                   '來源影片ID': plan['video_id'], '序': '1',
                   '價位說明': re.sub(r'[,，\s]', '', str(item['trade_review']['price'])) if trade_insert else '未說明',
                   '方向': LABEL[cat], '持有態度': '續抱'}
            field = '說明重點' if new_sheet == '會員持股' else '理由摘錄'
            row[field] = item['text']
            # 持股表頭曾隨版本改變，設定已知的立場欄位。
            for stance in ('態度', '立場', '目前立場', '持有態度', '持股態度'):
                if stance in head:
                    row[stance] = '續抱'
            changes.append({'kind': 'insert', 'sheet': new_sheet,
                            'cells': [row.get(h, '') for h in head], 'item': item})
            continue
        if len(candidates) != 1:
            raise ValueError('修正身分不存在或不唯一：' + code)
        index, old = candidates[0]
        field = '說明重點' if old_sheet == '會員持股' else '理由摘錄'
        if (old.get('來源影片ID') != reviewed_source(item, plan) or
                sha(old.get(field, '')) != item.get('previous_note_sha256')):
            raise ValueError('來源或說明指紋改變，保留現值：' + code)
        if old_cat in ('buy', 'sell') and not historic_ok:
            raise ValueError('更正歷史誤記成交須另附已覆核的主體與實際事件日')
        if old_cat in ('buy', 'sell'):
            earlier = [dict(zip(tables[old_sheet][0], cells)) for cells in tables[old_sheet][1:]]
            if not any(normalize_day(r.get('日期')) == event_date and
                       str(r.get('代號') or '').strip() == code and
                       category(old_sheet, r) == old_cat for r in earlier):
                raise ValueError('實際事件日沒有相應交易；先核對完整帳本，不移除：' + code)
        if item.get('action') == 'delete':
            changes.append({'kind': 'delete', 'sheet': old_sheet,
                            'index': index, 'item': item})
            continue
        if item.get('action') != 'update':
            raise ValueError('不認得的修正動作')
        new = dict(old)
        new[field] = item['text']
        if item.get('clear_non_trade_price') is True:
            if old_sheet != '操作紀錄' or old_cat not in ('watch_watch', 'watch_avoid'):
                raise ValueError('只可清除觀望列誤填的非股價數字')
            if not item.get('non_trade_price_review_reason'):
                raise ValueError('清除非股價數字須附原句覆核理由')
            new['價位說明'] = '未說明'
        if old_sheet == '操作紀錄':
            new['方向'] = LABEL[cat]
        changes.append({'kind': 'update', 'sheet': old_sheet, 'index': index,
                        'cells': [new.get(h, '') for h in head], 'item': item})
    return changes


def projected(tables, changes):
    out = {name: [list(r) for r in values] for name, values in tables.items()}
    for change in changes:
        if change['kind'] == 'update':
            out[change['sheet']][change['index'] - 1] = change['cells']
    for name in out:
        for change in sorted((c for c in changes if c['sheet'] == name and
                              c['kind'] == 'delete'), key=lambda c: c['index'], reverse=True):
            del out[name][change['index'] - 1]
    for change in changes:
        if change['kind'] == 'insert':
            out[change['sheet']].append(change['cells'])
    return out


def requests_for(changes, ids, receipt_rows):
    def cells(values):
        return [{'userEnteredValue': {'stringValue': str(x)}} for x in values]
    requests = []
    for c in changes:
        if c['kind'] == 'update':
            requests.append({'updateCells': {
                'start': {'sheetId': ids[c['sheet']], 'rowIndex': c['index'] - 1, 'columnIndex': 0},
                'rows': [{'values': cells(c['cells'])}], 'fields': 'userEnteredValue'}})
    for name in TABLES:
        for c in sorted((c for c in changes if c['sheet'] == name and c['kind'] == 'delete'),
                        key=lambda c: c['index'], reverse=True):
            requests.append({'deleteDimension': {'range': {
                'sheetId': ids[name], 'dimension': 'ROWS',
                'startIndex': c['index'] - 1, 'endIndex': c['index']}}})
    for c in changes:
        if c['kind'] == 'insert':
            requests.append({'appendCells': {'sheetId': ids[c['sheet']],
                'rows': [{'values': cells(c['cells'])}], 'fields': 'userEnteredValue'}})
    requests.append({'appendCells': {'sheetId': ids['修正建議'],
        'rows': [{'values': cells(row)} for row in receipt_rows], 'fields': 'userEnteredValue'}})
    return requests


def verify_final(tables, plan):
    for item in plan['items']:
        tab = '會員持股' if item['category'] == 'holdings' else '操作紀錄'
        rows = [dict(zip(tables[tab][0], cells)) for cells in tables[tab][1:]]
        rows = [r for r in rows if normalize_day(r.get('日期')) == plan['date'] and
                str(r.get('代號', '')).strip() == item['code'] and
                r.get('來源影片ID') == reviewed_source(item, plan)]
        if item['action'] == 'delete':
            # 同一份計畫在同一張表另有本股的新列（觀望注意改成今日買入）：只確認被移除的那一類已經不在
            if any(other is not item and other['action'] != 'delete' and other['code'] == item['code']
                   and (other['category'] == 'holdings') == (item['category'] == 'holdings') for other in plan['items']):
                rows = [r for r in rows if category(tab, r) == item['category']]
            if rows:
                raise ValueError('待移除的當日錯列仍存在：' + item['code'])
        else:
            rows = [r for r in rows if category(tab, r) == item['category']]
            field = '說明重點' if tab == '會員持股' else '理由摘錄'
            if len(rows) != 1 or rows[0].get(field) != item['text']:
                raise ValueError('修正後分類／說明未一致：' + item['code'])
            if item.get('clear_non_trade_price') is True and rows[0].get('價位說明') != '未說明':
                raise ValueError('非股價數字尚未清除：' + item['code'])
            if item.get('previous_category') and item['previous_category'] != item['category']:
                if any(category(tab, r) == item['previous_category'] for r in
                       [dict(zip(tables[tab][0], x)) for x in tables[tab][1:]]
                       if normalize_day(r.get('日期')) == plan['date'] and
                       str(r.get('代號', '')).strip() == item['code'] and
                       r.get('來源影片ID') == reviewed_source(item, plan)):
                    raise ValueError('舊分類未移除：' + item['code'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--date', required=True)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--inspect-only', action='store_true')
    args = parser.parse_args()
    if args.apply and args.inspect_only:
        raise ValueError('inspect-only不能同時寫入')
    sys.path.insert(0, str(ROOT / 'pipeline'))
    sys.path.insert(0, str(ROOT / 'scripts' / 'daily_review'))
    import common  # noqa: F401  雲端環境的金鑰是 Base64 一行，先還原成 JSON（2026/11/10：排程才能在推送前預覽）
    import pipeline as pl
    from apply_reviewed_points import source_quote
    from backup_archive import backup_tables
    day = pl.norm_date(args.date)
    plan_path = ROOT / 'scripts/repairs' / (day.replace('/', '-') + '-source-review.json')
    if args.inspect_only and not plan_path.exists():
        # 還沒有計畫時先看保存的原稿：計畫的引句必須逐字來自流程實際讀的那一份（可能是後台投稿的 MANUAL 列），
        # 不能用網站顯示的另一份。唯讀：模型0、備份0、寫入0、寄送0。
        source = {}
        raw, _ = pl.existing_transcript(pl.open_sheets(), '', day, snapshot=source)
        print('原稿來源', json.dumps({k: v for k, v in source.items() if not isinstance(v, (list, dict))}, ensure_ascii=False))
        print('原稿指紋', sha(raw), '字數', len(raw))
        print('===== 原稿開始 =====')
        for i in range(0, len(raw), 400):
            print(raw[i:i + 400])
        print('===== 原稿結束 =====')
        print('唯讀原稿核對完成；模型0、備份0、寫入0、寄送0')
        return
    plan = json.loads(plan_path.read_text(encoding='utf-8'))
    if plan['date'] != day or not plan.get('authorization') or not plan.get('review_basis'):
        raise ValueError('缺少日期一致的授權及來源審核說明')
    book = pl.open_sheets()
    source = {}
    raw, _ = pl.existing_transcript(book, '', day, snapshot=source)
    if sha(raw) != plan['raw_sha256'] or source.get('video_id') != plan['video_id']:
        raise ValueError('原稿指紋／影片已變，未寫入')
    for item in plan['items']:
        if not item.get('rationale') or not item.get('quotes'):
            raise ValueError('缺少分類或刪除依據：' + item['code'])
        for quote in item['quotes']:
            source_quote(raw, quote)
        if item['action'] != 'delete' and not item.get('text'):
            raise ValueError('缺少書面說明')
    worksheets = {n: book.worksheet(n) for n in TABLES + ('修正建議',)}
    tables = {n: pl.sheets_retry(worksheets[n].get_all_values) for n in worksheets}
    if not args.apply:
        for tab in TABLES:
            for cells in tables[tab][1:]:
                r = dict(zip(tables[tab][0], cells))
                if normalize_day(r.get('日期')) == day:
                    print('來源列', tab, r.get('代號'), category(tab, r),
                          r.get('來源影片ID'), sha(r.get('說明重點') or r.get('理由摘錄') or ''))
                    target = any(i['code'] == str(r.get('代號') or '') for i in plan['items'])
                    if args.inspect_only and target and r.get('來源影片ID') in (
                            plan['video_id'], 'MANUAL-' + day.replace('/', '')):
                        print('計畫原列', json.dumps({'code': str(r.get('代號') or ''),
                            'category': category(tab, r), 'sourceId': r.get('來源影片ID'),
                            'note': r.get('說明重點') or r.get('理由摘錄') or ''}, ensure_ascii=False))
    if args.inspect_only:
        print('當日文章寄送狀態', pl._daily_article_status(book, day))
        print('唯讀原列核對完成；模型0、備份0、寫入0、寄送0')
        return
    ledger_names = [w.title for w in book.worksheets()
                    if w.title in ('寄送帳本', 'LINE 寄送帳本')]
    # 2026/11/13：只記當天整理信相關的列（見 delivery_guard.py）；整張表指紋會被同時間的 LINE 對話、卡片誤判。
    ledger_before = {n: book.worksheet(n).get_all_values() for n in ledger_names}
    sent = pl._daily_article_status(book, day)
    receipt = '來源核對修正:' + digest(plan)
    complete = any(receipt in str(row) for row in tables['修正建議'][1:])
    names = {str(k): pl._display_name(v) for k, v in pl.get_code_map().items()}
    names_expected = {i['code']: pl._display_name(i['name']) for i in plan['items']}
    for code, name in names_expected.items():
        if names.get(code) != name:
            raise ValueError('官方名稱核對未通過：' + code)
    if complete:
        verify_final(tables, plan)
        print('既有原子收據與正式資料一致；不重寫，只接續刷新')
    else:
        # 純規劃器使用的名稱保留正式顯示寫法。
        changes = make_changes(tables, plan, {i['code']: i['name'] for i in plan['items']})
        expected = projected(tables, changes)
        verify_final(expected, plan)
        for c in changes:
            print(c['kind'], c['item']['code'], c['item']['name'],
                  LABEL[c['item']['category']], c['item']['rationale'])
        print('原文及官方身分核對通過；計畫', len(changes), '筆；模型0、寄送0')
        if not args.apply:
            return
        backup_tables(pl, book, TABLES + ('每日推播內容',))
        for name, values in tables.items():
            # 2026/11/10：簡訊解析會在表尾補新列；只要原有各列（含要改的列）不變就放行，表尾新增的列不影響這次寫入。
            if not prefix_unchanged(values, worksheets[name].get_all_values()):
                raise ValueError('備份期間資料變動，未寫入：' + name)
        fresh = {}
        latest, _ = pl.existing_transcript(book, plan['video_id'], day, snapshot=fresh)
        if sha(latest) != plan['raw_sha256']:
            raise ValueError('備份期間原稿變動，未寫入')
        stamp = datetime.now(pl.TAIPEI).strftime('%Y/%m/%d %H:%M:%S')
        meta = json.dumps({'receipt': receipt, 'plan': plan}, ensure_ascii=False)
        row = [stamp, day, '來源核對修正', '逐字稿公開列', '', '', meta,
               '已套用（獨立備份可復原）', stamp]
        logs = [row]
        for item in plan['items']:
            if item['action'] == 'delete':
                continue
            tab = '會員持股' if item['category'] == 'holdings' else '操作紀錄'
            edit = {'v': 1, 'sourceId': reviewed_source(item, plan), 'sourceSha256': plan['raw_sha256'],
                    'category': item['category'], 'note': item['text']}
            logs.append([stamp, day, '保留人工說明', tab, item['name'], item['code'],
                         json.dumps(edit, ensure_ascii=False), '已套用（人工說明）', stamp])
        requests = requests_for(changes, {n: w.id for n, w in worksheets.items()}, logs)
        # 寫入結果不明時不重試；再次執行先核對收據與最終狀態。
        book.batch_update({'requests': requests})
        after = {n: worksheets[n].get_all_values() for n in TABLES}
        for name in TABLES:
            # get_all_values會省略尾端空白儲存格，須先正規化再比對；表尾由其他程序新增的列不算非預期變動。
            if not prefix_unchanged(expected[name], after[name]):
                raise RuntimeError('原子寫入後非預期變動，需核對備份：' + name)
        verify_final(after, plan)
        print('正式列逐欄讀回一致；其他日期與受保護來源未變')
    if not args.apply:
        return
    steps = ['smsmail', 'tracker', 'perf']
    if any(item.get('historical_trade_review') or item.get('trade_review') for item in plan['items']):
        steps.insert(2, 'perfhist')
    result = pl.maybe_refresh_site(force=True, only=steps, date_str=day) or {}
    if not result.get('ok'):
        raise RuntimeError('資料已保存；只需重跑本模式接續刷新，不重新判讀')
    verify_final({n: worksheets[n].get_all_values() for n in TABLES}, plan)
    now_sent = pl._daily_article_status(book, day)
    if status_regressed(sent, now_sent):
        raise RuntimeError(f'當天整理信寄送狀態從「{sent}」退回「{now_sent}」，會再寄一次，請核對')
    problems = [p for n, v in ledger_before.items()
                for p in resend_problems(v, book.worksheet(n).get_all_values(), day, n)]
    if problems:
        raise RuntimeError('當天整理信疑似重寄，請核對：' + '；'.join(problems[:3]))
    print(f'分類／說明正式讀回、郵件查詢／持股／績效刷新成功；當天整理信沒有重寄（寄送狀態 {sent or "無"} → {now_sent or "無"}）')


if __name__ == '__main__':
    main()
