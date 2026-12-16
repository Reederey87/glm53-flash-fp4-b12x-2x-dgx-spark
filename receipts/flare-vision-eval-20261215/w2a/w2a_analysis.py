"""T vs V window-2a analysis: speed, MTP, mixed overlap p99, pool, memory."""
import json, math, statistics, sys
from collections import defaultdict
from pathlib import Path

root = Path(sys.argv[1])
arms = {'T': ['t1', 't2'], 'V': ['v1', 'v2']}


def rows(path):
    return [json.loads(l) for l in path.read_text().splitlines()]


def p99(xs):
    xs = sorted(xs)
    return xs[math.ceil(.99 * len(xs)) - 1]


out = {}
for arm, dirs in arms.items():
    prefill, decode, mtp = defaultdict(list), defaultdict(list), defaultdict(lambda: [0, 0, 0])
    exposed, mixed_ttft = [], defaultdict(list)
    exposed_by_dir = {}
    for d in dirs:
        for r in rows(root / d / 'speed.jsonl')[1:]:
            if r.get('kind') == 'prefill':
                tot = sum(q['prompt_tokens'] for q in r['requests'])
                prefill[r['concurrency'], r['length']].append(tot / r['wall_s'])
            elif r.get('kind') == 'decode':
                k = r['task'], r['concurrency']
                decode[k].append(statistics.median(q['decode_tok_s'] for q in r['requests']))
                s = r['speculative_delta']
                m = mtp[k]
                m[0] += s['accepted']; m[1] += s['draft_tokens']; m[2] += s['drafts']
        mine = []
        for r in rows(root / d / 'mixed.jsonl')[1:-1]:
            if r.get('event') == 'request' and r['case'] != 'decode_overlap':
                mixed_ttft[r['case'], r['id']].append(r['ttft_s'])
        by = defaultdict(dict)
        for r in rows(root / d / 'mixed.jsonl')[1:-1]:
            if r.get('event') == 'request' and r['case'] == 'decode_overlap':
                by[r['rep']][r['id']] = r
        for rep, g in by.items():
            begin = min(g[n]['start_s'] for n in ('long', 'short'))
            end = max(g[n]['end_s'] for n in ('long', 'short'))
            for n in ('decode0', 'decode1'):
                t = g[n]['delivery_times_s']
                mine += [b - a for a, b in zip(t, t[1:]) if a < end and b > begin]
        exposed_by_dir[d] = p99(mine)
        exposed += mine
    pool = {d: (root / d / 'pool').read_text().split() for d in dirs}
    mem = {d: {f: (root / d / f).read_text().split() for f in ('postload0', 'postload1')} for d in dirs}
    out[arm] = dict(prefill=prefill, decode=decode, mtp=mtp, exposed=exposed,
                    exposed_by_dir=exposed_by_dir, pool=pool, mem=mem, mixed_ttft=mixed_ttft)

T, V = out['T'], out['V']
med = statistics.median
print('== prefill aggregate tok/s (median of 6 reps), V vs T')
for k in sorted(T['prefill']):
    t, v = med(T['prefill'][k]), med(V['prefill'][k])
    sep = 'SEP' if (min(V['prefill'][k]) > 1.02 * max(T['prefill'][k]) or max(V['prefill'][k]) < .98 * min(T['prefill'][k])) else ''
    print(f'c{k[0]} {k[1]:>6}: T {t:8.1f}  V {v:8.1f}  {100*(v/t-1):+6.2f}% {sep}')
print('== decode per-request tok/s (median of rep medians)')
for k in sorted(T['decode']):
    t, v = med(T['decode'][k]), med(V['decode'][k])
    print(f'{k[0]:5} c{k[1]}: T {t:6.2f}  V {v:6.2f}  {100*(v/t-1):+6.2f}%')
print('== MTP draft acceptance (accepted/draft_tokens) and mean length 1+acc/drafts')
for k in sorted(T['mtp']):
    ta, td, tn = T['mtp'][k]; va, vd, vn = V['mtp'][k]
    print(f'{k[0]:5} c{k[1]}: T {100*ta/td:5.1f}% L{1+ta/tn:.3f}  V {100*va/vd:5.1f}% L{1+va/vn:.3f}  {100*(va/vd-ta/td):+5.2f} pp')
print('== decode_overlap exposed gap p99 (s)')
print('T', T['exposed_by_dir'], 'pooled', round(p99(T['exposed']), 4), 'n', len(T['exposed']))
print('V', V['exposed_by_dir'], 'pooled', round(p99(V['exposed']), 4), 'n', len(V['exposed']))
print('== mixed TTFT medians (s) for long requests')
for k in sorted(T['mixed_ttft']):
    if k[1] in ('0', 'long'):
        print(k, round(med(T['mixed_ttft'][k]), 3), round(med(V['mixed_ttft'][k]), 3))
print('== pool', {a: out[a]['pool'] for a in out})
print('== postload', {a: out[a]['mem'] for a in out})
