#!/usr/bin/env python3
"""一次性程式盤點（2026/12/08 管理者：「只跑一次的東西，跑完、測試完成就刪除，以節省程式碼篇幅」）。

規則：只為某一天、某一檔股票或某次搬遷寫的程式（工作流程、腳本、Apps Script 函式），
在檔案開頭或函式說明寫上標記「一次性（用完即刪）」。跑完並讀回驗證後，就在同一次提交把它刪掉。
忘了刪的，每週流程檢討會用這支程式列出「標記超過 7 天還在」的項目，放進 LINE 卡片問管理者要不要刪。

    python scripts/one_time_audit.py [--days 7] [--json]

只看程式碼（scripts/、pipeline/、public-site/gas-source/、site-api/、.github/workflows/、根目錄 .py），
不看文件。回歸測試不是一次性程式，不要加標記。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MARK = '一次性（用完即刪）'
CODE_DIRS = ('scripts/', 'pipeline/', 'public-site/gas-source/', 'site-api/', '.github/workflows/')
TAIPEI = timezone(timedelta(hours=8))


def git(*args):
    return subprocess.run(['git', *args], cwd=ROOT, capture_output=True, text=True, encoding='utf-8').stdout


def in_scope(path: str) -> bool:
    if path == 'scripts/one_time_audit.py' or Path(path).name.startswith('test_'):
        return False
    return path.startswith(CODE_DIRS) or ('/' not in path and path.endswith('.py'))


def marked_lines(files: dict[str, str]):
    """純函式：{路徑: 內容} → [(路徑, 行號, 那一行)]。"""
    out = []
    for path, text in sorted(files.items()):
        if not in_scope(path):
            continue
        for i, line in enumerate(text.splitlines(), 1):
            if MARK in line:
                out.append((path, i, line.strip()[:160]))
    return out


def overdue(items, today: date, days=7):
    """純函式：items 每項帶 since（標記那一行的提交日）；回傳標記超過 days 天的（舊的在前）。"""
    cutoff = today - timedelta(days=days)
    return sorted((x for x in items if x['since'] and x['since'] <= cutoff), key=lambda x: (x['since'], x['path'], x['line']))


def line_since(path, line):
    """標記那一行最早寫進 repo 的日期（git blame；還沒提交的回今天）。"""
    out = git('blame', '-L', f'{line},{line}', '--porcelain', '--', path)
    for row in out.splitlines():
        if row.startswith('committer-time '):
            return datetime.fromtimestamp(int(row.split()[1]), TAIPEI).date()
    return datetime.now(TAIPEI).date()


def scan(days=7, today=None):
    today = today or datetime.now(TAIPEI).date()
    files = {}
    for p in git('ls-files').splitlines():
        if in_scope(p):
            try:
                files[p] = (ROOT / p).read_text(encoding='utf-8')
            except (OSError, UnicodeDecodeError):
                continue
    items = [{'path': p, 'line': n, 'text': t, 'since': line_since(p, n)} for p, n, t in marked_lines(files)]
    return items, overdue(items, today, days)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--days', type=int, default=7)
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args()
    items, late = scan(a.days)
    if a.json:
        print(json.dumps([dict(x, since=str(x['since'])) for x in late], ensure_ascii=False))
        return 0
    print(f'一次性程式：標記 {len(items)} 處，超過 {a.days} 天還沒刪 {len(late)} 處')
    for x in late:
        print(f"  {x['path']}:{x['line']}（{x['since']} 起）{x['text']}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
