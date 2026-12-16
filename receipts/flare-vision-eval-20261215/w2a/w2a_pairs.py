"""Paired V vs T per point: pairs (t1,v1) and (t2,v2); robust loss = both pairs worse than -2%."""
import json, statistics, sys
from collections import defaultdict
from pathlib import Path
root = Path(sys.argv[1])
def load(d):
    pre, dec, mtp = defaultdict(list), defaultdict(list), defaultdict(lambda: [0, 0, 0])
    for l in (root / d / 'speed.jsonl').read_text().splitlines()[1:]:
        r = json.loads(l)
        if r.get('kind') == 'prefill':
            pre['prefill', r['concurrency'], r['length']].append(sum(q['prompt_tokens'] for q in r['requests']) / r['wall_s'])
        elif r.get('kind') == 'decode':
            k = 'decode', r['concurrency'], r['task']
            dec[k].append(statistics.median(q['decode_tok_s'] for q in r['requests']))
            s = r['speculative_delta']; m = mtp[r['concurrency'], r['task']]
            m[0] += s['accepted']; m[1] += s['draft_tokens']; m[2] += s['drafts']
    return {k: statistics.median(v) for k, v in {**pre, **dec}.items()}, mtp
A = {d: load(d) for d in ('t1', 'v1', 'v2', 't2')}
outside, robust = [], []
print('point                   pair1(v1/t1) pair2(v2/t2)  median')
for k in sorted(A['t1'][0]):
    c1 = A['v1'][0][k] / A['t1'][0][k] - 1; c2 = A['v2'][0][k] / A['t2'][0][k] - 1
    m = (c1 + c2) / 2
    flag = ('ROBUST' if c1 < -.02 and c2 < -.02 else '') + (' OUT' if abs(m) > .02 else '')
    if abs(m) > .02: outside.append(k)
    if c1 < -.02 and c2 < -.02: robust.append(k)
    print(f'{str(k):24} {100*c1:+7.2f}%     {100*c2:+7.2f}%   {100*m:+7.2f}% {flag}')
print('outside +/-2% (median):', len(outside), 'robust losses:', robust)
print('MTP rate pp, length:')
for k in sorted(A['t1'][1]):
    def rate(d): a, t, n = A[d][1][k]; return a / t, 1 + a / n
    for p, (t, v) in enumerate((('t1', 'v1'), ('t2', 'v2')), 1):
        (tr, tl), (vr, vl) = rate(t), rate(v)
        print(f'  {k} pair{p}: {100*(vr-tr):+5.2f} pp  L {vl-tl:+.3f}', end='')
    print()
