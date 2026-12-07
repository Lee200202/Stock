"""把「直播畫面辨識」交接資料打包成一個 zip，給沒有 repo 存取權的 AI（2026/12/07）。

    python scripts/handoff/build_screen_handoff.py [--out scratch/handoff/screen-review.zip]

只收程式、文件與公開的讀取紀錄；不收任何金鑰、設定檔或試算表資料。
"""
import argparse
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILES = [
    'scripts/screen_identify.py',
    'scripts/screen_contracts.py',
    'scripts/screen_runtime.py',
    'scripts/test_screen_identify.py',
    'scripts/daily_review/vocab_learn.py',
    'scripts/daily_review/screen_refs.py',
    'scripts/daily_review/common.py',
    'transcript.py',
    '.github/workflows/screen-identify.yml',
    'docs/stock-skills/skills/stock-content-audit/references/screen-reading.md',
    'requirements.txt',
]
FOLDER = 'docs/畫面辨識交接'
BLOCK = ('.env', 'credential', 'secret', '.clasp', 'service_account')


def collect():
    paths = [ROOT / f for f in FILES] + sorted(p for p in (ROOT / FOLDER).rglob('*') if p.is_file())
    out = []
    for p in paths:
        rel = p.relative_to(ROOT).as_posix()
        if any(b in rel.lower() for b in BLOCK):
            raise SystemExit('拒收可能含機密的檔案：' + rel)
        if not p.exists():
            print('略過（不存在）：' + rel, file=sys.stderr)
            continue
        out.append((p, rel))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=str(ROOT / 'scratch' / 'handoff' / 'screen-review.zip'))
    a = ap.parse_args()
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    files = collect()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for p, rel in files:
            z.write(p, rel)
        z.writestr('VERSION.txt', f'Lee200202/Stock main {head}\n先讀 {FOLDER}/README.md\n')
    print(f'{out}：{len(files)} 個檔案（commit {head[:9]}）')


if __name__ == '__main__':
    main()
