# Vision in production on the v0.7.5 stack, 2026-12-17

**Outcome: V serves production by owner decision; its pre-registered gate did not pass.**
The live verdict was REVERT, and run policy `keep` left V in place, as the owner
asked before the deploy started ([`deploy-gate.txt`](deploy-gate.txt), last two
paragraphs). The only real failure was a 3.6 s pause in text while a 4K image was
being processed. The limit is 3 s.

- Production decision: [`recipes/flare-production-decision-20261217.json`](../../recipes/flare-production-decision-20261217.json)
  (sha256 `3966cf75…`, the bytes pinned on both ranks).
- Live recipe: [`live/recipe-flare-glm53.json`](live/recipe-flare-glm53.json). The repo's base
  recipe still describes the text release C, which is the reproducible rollback.
- Rollback to C: in the deploy kit, run `switch.sh revert control original <owner invocation>`
  (see `deploy-gate.txt`).

## What changed

| | C (previous production) | V (production since 2026-12-17) |
|---|---|---|
| Flare | `571a4471` + cap 512, arm `f754cd21` | `a0df39ba` (v0.7.5-2) + cap 512 (`0714e512`), arm `1b719af9` |
| Export stack | FlashInfer `e34540cc`, recipes `339ca580` | FlashInfer `2a609f33`, recipes `ba577682`, stack-075 fixes |
| Core | text `61367345` (proxy ABI 14) | vision `cdcf8001` (proxy ABI 15), `image_concurrency 1` |
| Input | text | text and image |

Everything else stayed the same: checkpoint `76348ddb`, TP2, context parallel, 4 slots,
MTP3, chunk 4096 and reserve 4 GiB.

## Window 1: build and exports ([`window-kit/`](window-kit/), [`window-kit/gate.txt`](window-kit/gate.txt))

- Attempt 1 failed on a flaky upstream `flare-cli` test (`ParseIntError`) and restored C on its own.
  The kit now retries at most two named failing tests, at most twice (commit `9facc64`).
- Attempt 2 (15:14–17:29Z): 396 of 396 upstream tests passed on the first run. Both ranks passed
  the signed inspection and doctor checks. Then came the text core `24b39822` and the vision core
  `cdcf8001` ([`window-receipts/`](window-receipts/): accepted-core records with the full ids), after
  which C was restored and healthy.

## Live checks on V ([`deploy-kit/`](deploy-kit/), receipts in [`live/`](live/))

The comparison is against today's C runs cp0 and cp3, using the same scripts, seed, reps and
concurrencies.

| Check | Result | Gate |
|---|---|---|
| Prefill per request / aggregate prompt | median +0.9..+1.4% | pass |
| Decode, aggregate / per request (c≤4) | median +1.5..+8.0%; one point (c2 prose) below −4% vs both | inconclusive |
| MTP acceptance length / draft accept rate | median −1.2..+0.6% | pass |
| c8 aggregate decode and end-to-end | median +6.6..+6.7% | pass |
| Mixed-overlap gap p99 | 485 ms (≤ 616 ms) | pass |
| KV pool | 6,601,216 / 6,577,152 (98.6% / 98.3% of the C mean) | the two readings pass; the third (after a restart) was never taken |
| Lowest MemFree after load | 2.9 GiB (worker) | — |
| API smoke | 7/7 | pass |
| Image solo | passed | pass |
| Image matrix | queue, refusals, the formats PNG/JPEG/WEBP/GIF × 1 and 4, and the TTFT ladder (0.59 / 1.73 / 2.36 / 7.53 s at 361 / 1,036 / 2,691 / 7,973 image tokens) all passed; 4K interference failed, so the 5-image windows check after it never ran | **fail** |
| Replay, COCO128 inside the run | not reached | — |

**Interference detail** ([`live/mixdiag.out`](live/mixdiag.out), two extra reps per size on
the live V, run with [`live/mixdiag.py`](live/mixdiag.py)):

- 1024×768 passes both times. The worst text pause was 1.6–1.75 s, and p99 stayed inside the bound.
- 4K: the worst text pause was 3.55 and 3.64 s. On the uncapped v0.7.4 arm it was 5.23 s.
- The 4K image request runs about 55 s in total, longer than the three 1,200-token text streams in
  the first rep and than one of them in the second.
  That trips the client's "image outlasted text" check as well. That part comes from the test's
  design, not from a serving fault.

**After the run:**

- COCO128 on the live V (21:03–21:16Z, [`live/coco/`](live/coco/)): **passed**. 124/126 positive
  and 126/126 negative object questions, 0 invalid (gate: ≥ 114/126 per direction). A spot check
  of 8 of the 128 captions found them accurate; the owner has not reviewed all 128.
- Replay was not run. It needs a passing matrix and a restart (an outage).
