#!/usr/bin/env python3
"""盤中直播畫面辨識（2026/11/12 管理者）。

逐字稿只有聲音：主持人常說「這檔」「這一隻」「你看這個」，或股名被聽寫成別的字（「行程」＝勤誠），
名稱其實只出現在當時的畫面（K 線圖標題、報價視窗）。這支程式和每日聽打逐字稿用同一個方式——
把公開的 YouTube 網址與起訖秒數交給 Gemini（不下載影片）——請它找出這類時刻並讀出畫面上的股名與代號。

    python scripts/screen_identify.py [--date YYYY/MM/DD] [--force] [--dry-run]
    python scripts/screen_identify.py --date YYYY/MM/DD --dry-run --window 0:55:50-0:58:50   只重讀指定片段（2026/12/07）

結果寫進複核紀錄「畫面辨識」分頁（每一個時刻一列；沒找到也寫一列「無」，失敗寫一列「失敗」，
讓 11:40 的雲端複核知道已經跑過）。只讀影片與寫複核紀錄，不改網站、不寄信。
由 .github/workflows/screen-identify.yml 在回放處理好後執行；雲端複核用
scripts/daily_review/screen_refs.py 讀結果。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts' / 'daily_review'))

TAB = '畫面辨識'
SEGMENT_SECONDS = 15 * 60
FPS = float(os.environ.get('SCREEN_FPS', '0.5'))          # 兩秒一張畫面：讀得到標題，又不爆輸入量
CONFIDENCE = ('清楚', '模糊', '沒有顯示')
# 每段讀幾次（2026/11/12 管理者同意兩次一致才算清楚；設 1 回到單次讀取）。
PASSES = max(1, int(os.environ.get('SCREEN_PASSES', '2')))
# 2026/12/01：整段讀兩次後，兩次沒配成一對的時刻再「前後 10 秒重讀」確認（SCREEN_CUE=off 關掉重讀）。
CUE = os.environ.get('SCREEN_CUE', 'on').strip().lower() != 'off' and PASSES >= 2
CUE_PAD = int(os.environ.get('SCREEN_CUE_PAD', '10'))
CUE_MAX = int(os.environ.get('SCREEN_CUE_MAX', '24'))
# 2026/12/07 管理者：影片裡有呈現的股票都要抓出來。每段多讀一次「畫面股票清單」（只看標題列、每 4 秒一張），
# 預設關：實測準確度與請求數經管理者同意後再開（SCREEN_SHOWN=on 或 --shown）。只印出與附在結果檔，不寫複核紀錄。
SHOWN = os.environ.get('SCREEN_SHOWN', 'off').strip().lower() == 'on'
# 2026/12/07 管理者同意放寬模糊：同一代號兩次不同讀取一致、前後 45 秒沒有別檔 → 清楚（SCREEN_CODE_AGREED=off 關掉）。
CODE_AGREED = os.environ.get('SCREEN_CODE_AGREED', 'on').strip().lower() != 'off'
# 2026/12/11 管理者：快速翻圖、讀到不同股的時段用標題列重讀確認身分；每次最多 TITLE_MAX 段（每段 1 個請求）。
# 同日正式程式唯讀實測（run 48715638074）：力智那段正確，但 0:59 翻圖段（107 秒、每秒 1 張）七張讀錯三張，還把讀對的宜特、華孚標成畫面沒有；
# 之後同設定以每秒 2 張、≤90 秒各跑 3 次（翻圖段 7 檔、力智段 2 檔）代號 100% 一致（加上午共 4/4），改成固定每秒 2 張、每段最長 90 秒後重新開啟；
# 但同日正式程式第二次完整實測（run 48717236693，每秒 2 張、≤90 秒）翻圖段兩個重疊片段又讀錯三檔（兆利、美律、欣興），還把世紀鋼標成畫面沒有：
# 單獨試跑穩定、放進正式流程不穩定，依管理者「實測失敗不採用」關閉，不再調參數。SCREEN_TITLE_REREAD=on 才啟用（僅供試驗）。
TITLE_REREAD = os.environ.get('SCREEN_TITLE_REREAD', 'off').strip().lower() == 'on'
TITLE_MAX = int(os.environ.get('SCREEN_TITLE_MAX', '4') or 4)

# 純函式與模型介面拆開，方便離線測試；部署時須一起複製這兩個模組。
from screen_contracts import (hms, parse_report, check_codes, consensus, explicit, dedupe, not_listed, neighbor_check,
                              cue_windows, merge_cue, needs_cue, code_agreed, fast_flip_windows, mark_fast_flip,
                              reread_windows, apply_title_reread, parse_shown, check_shown, merge_shown)
from screen_runtime import Reader
import importlib.util
_completion_spec = importlib.util.spec_from_file_location('screen_completion', ROOT / 'pipeline/work_completion.py')
work_completion = importlib.util.module_from_spec(_completion_spec)
_completion_spec.loader.exec_module(work_completion)


def completed_batch(rows, day, source=''):
    """Only the latest dated batch counts; failed or partial attempts remain retryable."""
    def same_day(row):
        try:
            return work_completion.day_key(str(row.get('日期') or '')) == work_completion.day_key(day)
        except ValueError:
            return False
    matching = [r for r in rows if r.get('日期') and same_day(r)
                and (not source or source.startswith('MANUAL-') or r.get('影片ID') == source
                     # 2026/12/03：多支影片那一批，第 2 支起的列記自己的影片 ID，說明開頭是「影片=第N支」
                     or str(r.get('說明') or '').startswith('影片=第'))]
    if not matching:
        return None
    stamp = max(str(r.get('建立時間') or '') for r in matching)
    batch = [r for r in matching if str(r.get('建立時間') or '') == stamp]
    if any(r.get('狀態') in ('失敗', '部分失敗') for r in batch):
        return None
    return next((r for r in batch if r.get('影片ID') and r.get('狀態') in
                 ('待核對', '無', '已核對', '已採用', '已處理', '已確認', '完成',
                  '已上網站', '網站已有', '待你決定', '不需處理')), None)


def trading_day_check():
    """排程預檢：只用標準庫與休市表，印 run=true/false 給 GitHub。"""
    from zoneinfo import ZoneInfo
    from pipeline.market_holidays import why_closed
    reason = why_closed(datetime.now(ZoneInfo('Asia/Taipei')).date())
    print('run=' + ('false' if reason else 'true'))
    print(('略過：' + reason) if reason else '今日是台股交易日', file=sys.stderr)
    return 0


def main():
    if '--trading-day-check' in sys.argv:
        return trading_day_check()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--date', default='')
    ap.add_argument('--force', action='store_true', help='已經跑過也重跑（會再寫一批列）')
    ap.add_argument('--dry-run', action='store_true', help='只印結果，不寫複核紀錄')
    ap.add_argument('--check-only', action='store_true', help='只核對完成狀態，不呼叫模型、不寫試算表')
    ap.add_argument('--shown', action='store_true', help='每段多讀一次「畫面股票清單」（只印出、附在結果檔，不寫複核紀錄）')
    ap.add_argument('--shown-only', action='store_true', help='只讀畫面股票清單、不讀說法時刻（驗收用，必須搭配 --dry-run）')
    ap.add_argument('--timeline', action='store_true', help='選項 A：以畫面股票時間軸為主＋針對性高解析度覆核＋股價驗證（取代整段兩次說法時刻）')
    ap.add_argument('--prices', default='', help='當日股價對照 JSON 路徑（{代號: 收盤價}），供股價誤差驗證使用')
    ap.add_argument('--window', default='', help='只讀第一支影片的指定片段 h:mm:ss-h:mm:ss（必須搭配 --dry-run；最長 15 分鐘）')
    a = ap.parse_args()
    window = None
    if a.window.strip():
        from screen_contracts import parse_window
        window = parse_window(a.window)
        if not a.dry_run:
            raise SystemExit('--window 只供唯讀重讀，必須搭配 --dry-run（不寫複核紀錄）')
    if a.shown_only and not a.dry_run:
        raise SystemExit('--shown-only 只供驗收，必須搭配 --dry-run（不寫複核紀錄）')
    if (a.timeline or os.environ.get('SCREEN_MODE', '').strip().lower() == 'timeline') and not a.dry_run:
        # 2026/12/07：時間軸模式還在驗證，結果只印出；正式切換要等跨日實驗通過、管理者核准
        raise SystemExit('--timeline（SCREEN_MODE=timeline）目前只供驗收，必須搭配 --dry-run')
    expected_source = os.environ.get('SCREEN_SOURCE', '').strip()
    import transcript as tx
    from common import LOG_TABS, norm_day, now, open_log, rows_of
    day = norm_day(a.date) if a.date else now().strftime('%Y/%m/%d')
    target = datetime.strptime(day, '%Y/%m/%d').date()
    log = None if a.dry_run else open_log(ensure_tabs=not a.check_only)
    ws = log.worksheet(TAB) if log else None
    if ws is not None and not a.force:
        head, rows = rows_of(ws)
        done = completed_batch(rows, day, expected_source)
        if done:
            work_completion.record_completion('screen', day, source=expected_source or done['影片ID'])
            print(f'{day} 已經辨識過（畫面辨識分頁已有列）；要重跑加 --force')
            return 0
    if a.check_only:
        print(f'{day} 尚無完整辨識結果；只查狀態，不執行模型')
        return 0
    # 2026/12/03 管理者：直播中斷重開會有兩支以上影片。逐字稿要每一支都聽打完才接成一份寫入（取稿流程），
    # 畫面辨識也等每一支都回放就緒才開始，逐支讀完後一次寫入；每一列記是哪一支影片、那一支影片從頭算的時間。
    # 2026/12/09 管理者：和聽打同時開跑。回放還沒就緒（或還找不到影片）就每 2 分鐘再看，最多 SCREEN_WAIT_READY 秒；
    # 期限到了照原本的規則結束，原稿完成後的派發仍會再叫一次。
    wait_ready, waited_from = int(os.environ.get('SCREEN_WAIT_READY', '0') or 0), time.time()
    while True:
        videos = tx.find_videos(target, require_details=True)
        now_tp = datetime.now(tx.TAIPEI)
        if (videos and all(v.is_ready(now_tp) for v in videos)) or time.time() - waited_from + 120 > wait_ready:
            break
        print(f'{day} 回放還沒就緒（和聽打同時開跑），2 分鐘後再看；最多再等 {int(wait_ready - (time.time() - waited_from)) // 60} 分鐘', flush=True)
        time.sleep(120)
    if not videos:
        print(f'{day} 找不到當天的直播影片；不辨識')
        return 75 if expected_source else 0
    video = videos[0]
    if expected_source and not expected_source.startswith('MANUAL-') and video.id != expected_source:
        raise RuntimeError('就緒來源與目前頻道影片不一致，未啟動辨識；下次重新核對')
    now_tp = datetime.now(tx.TAIPEI)
    waiting = [(n, v) for n, v in enumerate(videos, 1) if not v.is_ready(now_tp)]
    if waiting:
        print(f'{day} 回放還沒處理好（'
              + '；'.join((f'第 {n} 支' if len(videos) > 1 else '') + v.status_text(now_tp) for n, v in waiting)
              + '）；下一輪再試')
        return 75 if expected_source else 0
    import vocab_learn as vl
    vocab_rows = vl.load_rows()
    learned_names, learned_pairs = vl.adopted(vocab_rows)
    print(f'提示裡的聽錯詞 {len(learned_pairs)} 個（只給聽到的詞，不給股名）')
    code_names = load_code_names()
    reader = Reader()
    if window:
        from screen_contracts import window_note
        if window[1] > videos[0].duration_sec:
            raise SystemExit('指定片段超過第一支影片長度')
        reader.extra_note = window_note(*window)
        videos = videos[:1]
        print(f'{day} 指定片段重讀 {hms(window[0])}–{hms(window[1])}（第一支影片；只印不寫表）')
    items, errors, foreign = [], [], []
    shown, shown_errors = [], []
    timeline_on = a.timeline or os.environ.get('SCREEN_MODE', '').strip().lower() == 'timeline'
    shown_on = SHOWN or a.shown or a.shown_only or timeline_on
    market_prices = load_market_prices(a.prices)
    if len(videos) > 1:
        print(f'{day} 同一天有 {len(videos)} 支影片，依開播先後逐支辨識，全部讀完才寫入')
    offset = 0
    # 前後 10 秒重讀的上限是整天共用，依各支影片長度分配（不能每支各用一份，否則請求數會超過 SCREEN_MAX_REQUESTS）。
    cue_left, dur_left = CUE_MAX, sum(v.duration_sec for v in videos)
    for n, v in enumerate(videos, 1):
        tag = f'第 {n} 支' if len(videos) > 1 else ''
        share = cue_left if n == len(videos) else -(-cue_left * v.duration_sec // max(dur_left, 1))
        plan = [window] if window else tx.plan_segments(v.duration_sec, SEGMENT_SECONDS)
        got, bad = ([], []) if (a.shown_only or timeline_on) else read_video(reader, v, plan, learned_pairs, code_names, foreign, day, tag, cue_limit=share)
        if shown_on:
            if timeline_on:
                got_shown, shown_bad = read_timeline_video(reader, v, plan, code_names, market_prices=market_prices, tag=tag, day=day)
            else:
                got_shown, shown_bad = read_shown_video(reader, v, plan, code_names, tag)
            for it in got_shown:
                it.update(video_id=v.id, part=n)
            shown += got_shown
            shown_errors += [tag + e for e in shown_bad]
        cue_left -= share
        dur_left -= v.duration_sec
        for it in got:
            it.update(video_id=v.id, part=n, offset=offset)
        items += got
        errors += [tag + e for e in bad]
        offset += v.duration_sec
    if foreign:
        print(f'不是台股個股、不列 {len(foreign)} 處：' + '、'.join(sorted({f"{it['time']} {it.get('name') or it.get('heard')}" for it in foreign})))
    stamp = now().strftime('%Y/%m/%d %H:%M:%S')
    for it in items:
        print(f"  {('第' + str(it['part']) + '支 ') if len(videos) > 1 else ''}{it['time']} {it['confidence']} {it['code']} {it['name']}｜{it.get('heard', '')}｜{it['said']}｜"
              f"{it.get('scene')}/{it.get('target_match')}/{it.get('speech_kind')} {it['note']}"
              + ('（有說出名稱，不列）' if explicit(it) else ''))
    known = list(tx.VOCABULARY.split(',')) + learned_names + known_day_names(tx, day)
    new_words = vl.learn(items, known, learned_pairs, code_names)
    seen = {(r.get('類型'), r.get('聽到'), r.get('股名')) for r in vocab_rows}
    new_words = [w for w in new_words if (w['類型'], w['聽到'], w['股名']) not in seen]
    for w in new_words:
        print(f"  學到{w['類型']}：{w['聽到']} → {w['股名']} {w['代號']}（{w['次數']} 次，{w['時間']}）")
    moment_codes = {it.get('code') for it in items if it.get('code')}   # 畫面股票清單比對用（含有說出名稱的時刻）
    explicit_n = sum(1 for it in items if explicit(it))
    items = [it for it in items if not explicit(it)]
    print(f'有說出名稱的 {explicit_n} 處不列；要看畫面的 {len(items)} 處')
    result_path = Path(os.environ.get('SCREEN_RESULT_PATH', f'scratch/screen-identify/results-{time.time_ns()}.json'))
    result_path.parent.mkdir(parents=True, exist_ok=True)
    if shown_on:
        print_shown(shown, moment_codes, shown_errors)
    result_path.write_text(json.dumps({'date': day, 'video_id': video.id, 'video_ids': [v.id for v in videos], 'complete': not errors,
                                      'items': items, 'failed_segments': len(errors),
                                      'shown': shown if shown_on else None, 'shown_failed_segments': len(shown_errors)},
                                     ensure_ascii=False, indent=2), encoding='utf-8')

    head = LOG_TABS[TAB]
    rows = [{'建立時間': stamp, '日期': day, '影片ID': it.get('video_id', video.id), '時間': it['time'], '講者原話': it['said'],
             '畫面股名': it['name'], '代號': it['code'], '把握': it['confidence'], '說明': ((f"影片=第{it['part']}支；" if len(videos) > 1 else '') + f"scene={it.get('scene')}；topic={it.get('target_match')}；{it['note']}")[:160], '狀態': '待核對', '處理說明': ''}
            for it in items]
    if not rows:
        rows = [{'建立時間': stamp, '日期': day, '影片ID': video.id, '時間': '', '講者原話': '', '畫面股名': '', '代號': '', '把握': '',
                 '說明': '；'.join(errors)[:300] if errors else '整支影片沒有找到要看畫面才知道股名的地方',
                 '狀態': '失敗' if errors and not items else '無', '處理說明': ''}]
    elif errors:
        rows.append({'建立時間': stamp, '日期': day, '影片ID': video.id, '時間': '', '講者原話': '', '畫面股名': '', '代號': '',
                     '把握': '', '說明': ('部分片段失敗：' + '；'.join(errors))[:300], '狀態': '部分失敗', '處理說明': ''})
    print(f'模型：{"、".join(reader.used) or "無"}；寫入 {len(rows)} 列' + ('（試跑，不寫入）' if a.dry_run else ''))
    if ws is not None:
        ws.append_rows([[r.get(h, '') for h in head] for r in rows], value_input_option='RAW')
    if log is not None and new_words:
        vws = log.worksheet(vl.TAB)
        vws.append_rows([[vocab_row(w, stamp, day).get(h, '') for h in vl.HEAD] for w in new_words], value_input_option='RAW')
        print(f'詞庫學習寫入 {len(new_words)} 列')
    if not errors and ws is not None:
        work_completion.record_completion('screen', day, source=expected_source or video.id)
    return 1 if errors else 0  # 部分失敗也必須在 Actions 顯示不完整


def read_video(reader, video, plan, learned_pairs, code_names, foreign, day, tag='', cue_limit=CUE_MAX):
    """讀一支影片：每段整段讀兩次並配對，再前後 10 秒重讀，最後鄰近檢查與去重。
    回 (items, errors)；items 的時間都是這一支影片從頭算（多支影片不能混在一起比時間）。"""
    url = f'https://www.youtube.com/watch?v={video.id}'
    print(f'{day} {tag}影片 {video.id}，{hms(video.duration_sec)}，分 {len(plan)} 段看畫面（fps={FPS}）')
    items, errors, observations = [], [], []
    for start, end in plan:
        reads = []
        for n in range(PASSES):
            try:
                got, dropped = parse_report(reader.read(url, start, end, learned_pairs), start, end)
            except RuntimeError as exc:
                print(f'  {hms(start)}–{hms(end)} 第 {n + 1} 次讀取失敗：{exc}')
                continue
            if got is None:
                print(f'  {hms(start)}–{hms(end)} 第 {n + 1} 次回覆不是 JSON 陣列或未完整')
                continue
            why = '、'.join(f'{k} {v} 筆' for k, v in dropped.items())
            print(f'  {hms(start)}–{hms(end)} 第 {n + 1} 次：{len(got)} 個時刻' + (f'（丟掉：{why}）' if why else ''))
            foreign += [it for it in got if not_listed(it, code_names)]
            reads.append(check_codes([it for it in got if not not_listed(it, code_names)], code_names, learned_pairs))
            observations += [dict(it, read=f'{start}#{n + 1}') for it in reads[-1]]
            for it in reads[-1]:   # 每次讀取的原始列（公開逐字稿本來就公開；之後調整合併規則不必再花請求）
                print(f"    #{n + 1} {it['time']} {it['confidence']} {it['code']} {it['name']}｜{it.get('heard', '')}｜"
                      f"{it.get('scene')}/{it.get('target_match')}/{it.get('speech_kind')}")
        if not reads:
            errors.append(f'{hms(start)}–{hms(end)} 讀取失敗')
            continue
        if PASSES == 1:
            merged = reads[0]
        else:
            merged = consensus(reads[0], reads[1] if len(reads) > 1 else [])
            print(f'  {hms(start)}–{hms(end)} 兩次一致 {sum(it["agreed"] for it in merged)} 處、只有一次 {sum(not it["agreed"] for it in merged)} 處'
                  + ('（第二次失敗，清楚全部降成模糊）' if len(reads) < 2 else ''))
        items.extend(merged)
    if CUE and items:
        items = cue_pass(reader, url, items, learned_pairs, code_names, foreign, video.duration_sec, cue_limit, observations)
    if PASSES > 1:
        items = neighbor_check(items)
    if CODE_AGREED and PASSES > 1 and code_names:
        before = {id(it) for it in items}
        items = code_agreed(items, observations, code_names)
        for it in items:
            if id(it) not in before:
                print(f"  放寬：{it['time']} {it['code']} {it['name']} 模糊→清楚（{it['note'][:40]}）")
    items = dedupe(items)
    flips = fast_flip_windows(observations)
    if flips:
        mark_fast_flip(items, flips)
        print('快速翻圖或讀法不一的時段（股名要逐秒核對）：' + '、'.join(f'{tag}{hms(a)}–{hms(b)} {n} 檔' for a, b, n in flips))
    if TITLE_REREAD:
        items = title_reread(reader, url, items, flips, code_names, video.duration_sec, tag)
    return items, errors


def title_reread(reader, url, items, flips, code_names, duration, tag=''):
    """2026/12/11 管理者：快速翻圖、讀到不同股的時段，用只讀左上角標題列的高取樣重讀確認身分（失敗就維持原結果）。"""
    wins = reread_windows(items, flips, limit=TITLE_MAX, ceil=duration)
    for a, b in wins:
        try:
            got, _ = parse_shown(reader.read_shown(url, a, b, fps=2.0, resolution='medium'), a, b)
        except RuntimeError as exc:
            print(f'  {tag}標題列重讀 {hms(a)}–{hms(b)} 失敗：{exc}（維持原結果）')
            continue
        if got is None:
            print(f'  {tag}標題列重讀 {hms(a)}–{hms(b)} 回覆不是 JSON 陣列（維持原結果）')
            continue
        segs = merge_shown(check_shown(got, code_names))
        print(f'  {tag}標題列重讀 {hms(a)}–{hms(b)}：' + ('、'.join(f"{hms(s['start'])}–{hms(s['end'])} {s.get('official') or s.get('name')} {s.get('code')} {s.get('confidence')}" for s in segs) or '沒有個股畫面'))
        items = apply_title_reread(items, (a, b), segs)
    return dedupe(items) if wins else items


def cue_pass(reader, url, items, learned_pairs, code_names, foreign, duration, limit=CUE_MAX, observations=None):
    """前後 10 秒重讀（2026/12/01 管理者）：兩次整段讀取沒配成一對的時刻，再讀一次附近片段確認。
    重讀失敗或超過上限都不算整段失敗（那一段已經讀到），只是那幾處維持「只讀到一次」。"""
    wins = cue_windows(items, pad=CUE_PAD, limit=max(0, limit), ceil=duration)
    skipped = sum(1 for it in items if needs_cue(it)) - sum(len(w['idx']) for w in wins)
    print(f'前後 {CUE_PAD} 秒重讀：{len(wins)} 段（涵蓋 {sum(len(w["idx"]) for w in wins)} 處）')
    results = []
    for w in wins:
        try:
            got, dropped = parse_report(reader.read_cue(url, w['start'], w['end'], learned_pairs), w['start'], w['end'])
        except RuntimeError as exc:
            print(f"  重讀 {hms(w['start'])}–{hms(w['end'])} 失敗：{exc}")
            results.append(None)
            continue
        if got is None:
            print(f"  重讀 {hms(w['start'])}–{hms(w['end'])} 回覆不是 JSON 陣列或未完整")
            results.append(None)
            continue
        foreign += [it for it in got if not_listed(it, code_names)]
        checked = check_codes([it for it in got if not not_listed(it, code_names)], code_names, learned_pairs)
        results.append(checked)
        if observations is not None:
            observations += [dict(it, read=f"cue{w['start']}") for it in checked]
        for it in checked:
            print(f"    重讀 {it['time']} {it['confidence']} {it['code']} {it['name']}｜{it.get('heard', '')}｜"
                  f"{it.get('scene')}/{it.get('target_match')}/{it.get('speech_kind')}")
    merged = merge_cue(items, wins, results, pad=CUE_PAD)
    print(f"重讀後一致 {sum(1 for it in merged if it.get('agreed'))} 處、只讀到一次 {sum(1 for it in merged if not it.get('agreed'))} 處"
          + (f'；超過上限沒重讀 {skipped} 處' if skipped > 0 else ''))
    return merged


def read_shown_video(reader, video, plan, code_names, tag=''):
    """畫面股票清單（2026/12/07）：每段一個請求，只讀標題列；失敗不影響主結果（列在 shown_errors）。回 (列, errors)。"""
    from screen_contracts import parse_shown, check_shown, merge_shown, shown_chunks
    url = f'https://www.youtube.com/watch?v={video.id}'
    rows, errors = [], []
    chunk = int(os.environ.get('SCREEN_SHOWN_CHUNK', '0') or 0)
    for start, end in shown_chunks(plan, chunk):
        try:
            got, dropped = parse_shown(reader.read_shown(url, start, end), start, end)
        except RuntimeError as exc:
            errors.append(f'{hms(start)}–{hms(end)} 畫面股票清單失敗：{exc}')
            continue
        if got is None:
            errors.append(f'{hms(start)}–{hms(end)} 畫面股票清單回覆不是 JSON 陣列')
            continue
        why = '、'.join(f'{k} {v} 筆' for k, v in dropped.items())
        print(f'  {tag}{hms(start)}–{hms(end)} 畫面股票清單：{len(got)} 檔次' + (f'（丟掉：{why}）' if why else ''))
        rows += got
    return merge_shown(check_shown(rows, code_names)), errors


def read_timeline_video(reader, video, plan, code_names, market_prices=None, tag='', day=''):
    """選項 A 主流程：第一階段 7.5 分鐘／1 fps 全片清單初掃 → 第二階段針對可疑／模糊／邊界段跑 high 解析度短片段覆核 → 代號表＋股價驗證。"""
    from screen_contracts import (parse_shown, check_shown, merge_shown, shown_chunks,
                                  shown_verify_windows, resolve_shown, price_mismatches, PRICE_TOLERANCE)
    url = f'https://www.youtube.com/watch?v={video.id}'
    chunk = int(os.environ.get('SCREEN_SHOWN_CHUNK', '450') or 450)
    fps = float(os.environ.get('SCREEN_SHOWN_FPS', '1.0'))
    verify_limit = int(os.environ.get('SCREEN_VERIFY_MAX', '16'))
    tol = float(os.environ.get('SCREEN_PRICE_TOLERANCE', str(PRICE_TOLERANCE)))
    chunks = shown_chunks(plan, chunk)
    chunk_bounds = sorted({s for s, _ in chunks[1:]})
    rows, errors = [], []
    for start, end in chunks:
        try:
            got, dropped = parse_shown(reader.read_shown(url, start, end, fps=fps), start, end)
        except RuntimeError as exc:
            errors.append(f'{hms(start)}–{hms(end)} 時間軸初掃失敗：{exc}')
            continue
        if got is None:
            errors.append(f'{hms(start)}–{hms(end)} 時間軸初掃回覆不是 JSON 陣列')
            continue
        why = '、'.join(f'{k} {v} 筆' for k, v in dropped.items())
        print(f'  {tag}{hms(start)}–{hms(end)} 時間軸初掃：{len(got)} 檔次' + (f'（丟掉：{why}）' if why else ''))
        # 2026/12/08 管理者：清單原始讀數也印出來（不多花請求），才查得出長列是初掃讀錯還是合併吞掉
        for r in got:
            print(f"      {hms(r['start'])}–{hms(r['end'])} {r.get('code') or '空'} {r.get('name') or ''} "
                  f"價={r.get('screen_price')} {r.get('confidence') or ''} {r.get('scene') or ''} "
                  f"標題={str(r.get('raw_title') or '')[:25]}")
        rows += got
    merged = merge_shown(check_shown(rows, code_names))
    market_prices = dict(market_prices or {})
    fetched = not market_prices
    if fetched:
        # 2026/12/07 管理者：股價接網站既有的行情資料（Worker 公開 API，不花模型請求）；覆核前先查，股價對不上的列要送覆核
        codes = sorted({r.get('code') for r in merged if r.get('code')})
        market_prices = fetch_market_prices(codes, day)
        print(f'  {tag}行情資料：{len(market_prices)}／{len(codes)} 檔查得到（{day}）')
    bad_price = price_mismatches(merged, market_prices, tol)
    wins = shown_verify_windows(merged, chunk_bounds=chunk_bounds, limit=verify_limit, ceil=video.duration_sec,
                                force=bad_price)
    verified_obs, completed_wins, failed_wins = [], [], []
    if wins:
        print(f'  {tag}高解析度覆核：{len(wins)} 段（涵蓋 {sum(len(w["idx"]) for w in wins)} 處待確認，'
              f'其中股價對不上 {len(bad_price & {i for w in wins for i in w["idx"]})} 處）')
    for w in wins:
        cands = [merged[i] for i in w['idx']]
        spot = set(w.get("tail") or ()) | set(w.get("mid") or ())
        parts = (['基本'] if not spot >= set(w['idx']) else []) + (['列尾'] if w.get('tail') else []) + (['中段'] if w.get('mid') else [])
        kind = '＋'.join(parts)
        head = f'    高解析度覆核 {hms(w["start"])}–{hms(w["end"])}（{kind}）'
        try:
            got_v, _ = parse_shown(reader.read_shown_verify(url, w['start'], w['end'], candidates=cands), w['start'], w['end'])
        except RuntimeError as exc:
            print(f'{head} 失敗：{exc}')
            failed_wins.append(w)
            continue
        model = (getattr(reader, 'used', None) or ['?'])[-1]
        if got_v is None:
            print(f'{head} 模型 {model} 回覆不是 JSON 陣列')
            failed_wins.append(w)
            continue
        # 2026/12/07 管理者：每個覆核窗的原始讀數都印出來（不多花請求），事後才能比對列尾切分與改判
        print(f'{head} 模型 {model}：{len(got_v)} 筆' + ('（回 []）' if not got_v else ''))
        for r in got_v:
            print(f"      {hms(r['start'])}–{hms(r['end'])} {r.get('code') or '空'} {r.get('name') or ''} "
                  f"價={r.get('screen_price')} {r.get('confidence') or ''} {r.get('scene') or ''} "
                  f"標題={str(r.get('raw_title') or '')[:25]} {str(r.get('note') or '')[:10]}")
        completed_wins.append(w)
        verified_obs += got_v
    extra = sorted({r.get('code') for r in verified_obs if r.get('code')} - set(market_prices))
    if fetched and extra:
        more = fetch_market_prices(extra, day)
        market_prices.update(more)
        print(f'  {tag}覆核讀到的新代號行情：{len(more)}／{len(extra)} 檔查得到')
    resolved = resolve_shown(merged, verified_obs, code_names, market_prices=market_prices,
                             price_tolerance=tol, chunk_bounds=chunk_bounds,
                             verified_windows=completed_wins, failed_windows=failed_wins)
    return resolved, errors


def load_market_prices(path=''):
    """載入當日市場股價對照表（{代號: 價格}），未提供或讀取失敗回空 dict。"""
    p = str(path or os.environ.get('SCREEN_PRICES_PATH', '')).strip()
    if not p:
        return {}
    try:
        data = json.loads(Path(p).read_text(encoding='utf-8'))
        return {str(k).strip().upper(): (v if isinstance(v, dict) else float(v)) for k, v in data.items() if v is not None}
    except Exception as exc:
        print(f'（股價對照表載不到，略過自動查價：{type(exc).__name__}）')
        return {}


SITE_API = 'https://zhangzhen-site-api.rainforecast2026-6fb.workers.dev/api'


def day_refs(item, day):
    """純函式：網站 apiGetBattleData 的一檔 → 這一天的參考價 {prev, low, high, last}；沒有可用資料回 None。
    11:30 執行時當天日 K 還沒落地：用前一交易日收盤＋當天盤中報價（quote.date＝當天）的最新／最高／最低。
    收盤後或補跑舊日期：用當天日 K 的高低收與前一交易日收盤。"""
    bars = [b for b in (item or {}).get('bars') or [] if b.get('date')]
    today = next((b for b in bars if b['date'] == day), None)
    before = [b for b in bars if b['date'] < day]
    out = {}
    if before:
        out['prev'] = before[-1].get('close')
    if today:
        out.update(low=today.get('low'), high=today.get('high'), last=today.get('close'))
    else:
        q = (item or {}).get('quote') or {}
        if q.get('date') == day:
            out.update(low=q.get('low'), high=q.get('high'), last=q.get('last'))
    out = {k: v for k, v in out.items() if isinstance(v, (int, float)) and v > 0}
    return out or None


def fetch_market_prices(codes, day):
    """網站既有的行情資料（Worker 公開唯讀 API；同 scripts/check_live_quotes.py 的呼叫方式），每 12 檔一批。讀不到的代號就不放。"""
    import urllib.request
    out = {}
    for i in range(0, len(codes), 12):
        batch = codes[i:i + 12]
        try:
            req = urllib.request.Request(SITE_API, data=json.dumps({'method': 'apiGetBattleData', 'args': [batch]}).encode(),
                                         headers={'Content-Type': 'application/json', 'Origin': 'https://lee200202.github.io',
                                                  'User-Agent': 'Mozilla/5.0'}, method='POST')
            with urllib.request.urlopen(req, timeout=60) as res:
                body = json.load(res)
            for item in ((body.get('result') or {}).get('items') or []):
                refs = day_refs(item, day)
                if refs:
                    out[str(item.get('code'))] = refs
        except Exception as exc:   # noqa: BLE001 - 讀不到就讓那幾檔維持模糊（嚴格把關）
            print(f'  行情資料讀取失敗（{type(exc).__name__}）：{"、".join(batch)}')
    return out


def print_shown(shown, moment_codes, errors):
    label = {'verified': '代號名稱一致', 'code_only': '代號對上、名稱不同', 'unverified': '代號表沒有'}
    clear_n = sum(1 for it in shown if it.get('confidence') == '清楚')
    price_n = sum(1 for it in shown if it.get('needs_price_check'))
    print(f'畫面股票清單 {len(shown)} 段（清楚 {clear_n}、模糊 {len(shown) - clear_n}、待查價 {price_n}）' + (f'；失敗：{"；".join(errors)}' if errors else ''))
    for it in shown:
        reason = it.get('verify_reason')
        if reason:
            extra = f'（{reason}）'
        else:
            extra = '' if it.get('status') == 'verified' else f"（{label.get(it.get('status', 'unverified'), '未核對')}" + (f"：代號表＝{it['official']}" if it.get('official') else '') + '）'
        price_txt = f" 價={it['screen_price']:g}" if it.get('screen_price') else ''
        anchor_txt = f"｜{it['anchor']}" if it.get('anchor') else ''
        flag = '' if (not moment_codes or it.get('code') in moment_codes) else '　＊說法時刻沒抓到'
        print(f"  {hms(it['start'])}–{hms(it['end'])} {it['scene']} {it.get('code') or it.get('raw_code') or '—'} {it['name']}"
              f"{price_txt} {it['confidence']}{extra}{anchor_txt}{flag}")

def vocab_row(w, stamp, day):
    """新股名：只在畫面左上角清楚、代號表兩欄一致、話題相同時才會學到，直接「已採用」（2026/11/12 管理者要自動學詞；
    它只是把真的股名加進聽打專有名詞，不認定任何一句是哪一檔）。聽錯：等雲端複核對原稿。"""
    new = w['類型'] == '新股名'
    return {**w, '建立時間': stamp, '日期': day, '狀態': '已採用' if new else '待核對',
            '說明': '畫面左上角清楚、代號表兩欄一致、話題相同' if new else '主持人說的音和畫面股名不同，待雲端複核對原稿'}


def load_code_names():
    """{代號: 簡稱}（主流程的上市櫃對照表，含快取）；載不到就回空，不核對。"""
    try:
        # transcript.py 先載入了 pipeline 套件（pipeline.market_holidays），import pipeline 會拿到套件而不是
        # pipeline/pipeline.py，所以直接用檔案路徑載入主流程。
        import importlib.util
        sys.path.insert(0, str(ROOT / 'pipeline'))
        spec = importlib.util.spec_from_file_location('stock_pipeline_main', ROOT / 'pipeline' / 'pipeline.py')
        pl = importlib.util.module_from_spec(spec)
        sys.modules['stock_pipeline_main'] = pl
        spec.loader.exec_module(pl)
        return dict(pl.get_code_map())
    except (Exception, SystemExit) as exc:                       # noqa: BLE001
        print(f'（代號表載不到，本輪清楚結果全部降為模糊：{type(exc).__name__}）')
        return {}


def known_day_names(tx, day):
    """聽打詞表裡當天會加的股名（操作紀錄、會員持股近兩週）。"""
    try:
        return tx.load_day_vocabulary(tx.open_sheets(), day)
    except (Exception, SystemExit) as exc:                       # noqa: BLE001
        print(f'（讀不到近兩週股名：{type(exc).__name__}）')
        return []


if __name__ == '__main__':
    sys.exit(main())
