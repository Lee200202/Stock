"""12/02 離線重播（不花模型請求）：把 evidence/replay-1202.json 送進 resolve_shown，對標準答案計分。

用法：python replay_1202.py [scripts 資料夾]   （預設本 repo 的 scripts/；傳舊版資料夾可比對舊規則）
下限＝清單股價未知的列當 None；上限＝當成覆核讀到的價（12/02 旺宏 72、宜鼎 883）。
先跑 merge_shown 再 resolve_shown（宜鼎長列在固定資料裡是合併前的兩列）。
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = Path(sys.argv[1]) if __name__ == '__main__' and len(sys.argv) > 1 else HERE.parents[2] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import screen_contracts as s  # noqa: E402

DATA = json.loads((HERE.parent / 'evidence' / 'replay-1202.json').read_text(encoding='utf-8'))


def resolve(bound):
    out = []
    for part in DATA['parts']:
        rows = []
        for src in part['rows']:
            r = {k: v for k, v in src.items() if k != 'list_price_unknown'}
            if bound == 'upper' and 'list_price_unknown' in src:
                r['screen_price'] = src['list_price_unknown']
            rows.append(r)
        rows = [{k: v for k, v in r.items() if k != 'reconstructed'} for r in rows]
        merged = s.merge_shown(s.check_shown(rows, DATA['names']))
        out += s.resolve_shown(merged, [dict(o) for o in part['obs']], DATA['names'],
                               market_prices=DATA['refs'], verified_windows=part['verified_windows'],
                               failed_windows=part['failed_windows'])
    return out


def score(rows):
    """清楚又正確：標準答案每段，有清楚列代號相同且時間重疊。假清楚：清楚列重疊到的答案段沒有一段代號相同。"""
    ans = [(s.to_sec(a), s.to_sec(b), c) for a, b, c in DATA['answer']]
    clear = [r for r in rows if r['confidence'] == '清楚']
    ok = [i for i, (a, b, c) in enumerate(ans)
          if any(r['code'] == c and r['start'] <= b and r['end'] >= a for r in clear)]
    fake = [r for r in clear
            if not any(c == r['code'] and r['start'] <= b and r['end'] >= a for a, b, c in ans)]
    return ok, fake


def main():
    for bound in ('lower', 'upper'):
        rows = resolve(bound)
        ok, fake = score(rows)
        print(f'== {bound}：清楚 {sum(r["confidence"] == "清楚" for r in rows)} 列；'
              f'清楚又正確 {len(ok)}／{len(DATA["answer"])}；假清楚 {len(fake)}')
        for r in rows:
            print(f"  {s.hms(r['start'])}–{s.hms(r['end'])} {r['code']} {r['name']} 價={r.get('screen_price')} "
                  f"{r['confidence']}（{r.get('verify_reason')}）")
        missed = [f'#{i + 1}' for i in range(len(DATA['answer'])) if i not in ok]
        print('  未清楚的答案段：' + '、'.join(missed))


if __name__ == '__main__':
    main()
