# Native readiness and watchdog checks, 2026-12-12

**Adopted on both Sparks.** Candidate and production readiness and the watchdog
now check for HTTP 200 and JSON status `ok`. The [registered gate](gate.txt)
compared the old HTTP-only predicate with the three updated scripts from #33.
Both hosts passed sleeping and malformed health fixtures before live testing.
The test kept the model awake throughout. External access remains unqualified.

## Live runs

| Launch | First-attempt KV | Minimum free KiB head / worker | c4 prose mean p99 gap |
|---|---:|---:|---:|
| [A1](A1.jsonl) | 6,990,336 | 1,947,520 / 1,829,868 | 182.1 ms |
| [B1](B1.jsonl) | 7,013,888 | 1,949,604 / 1,810,168 | 211.6 ms |
| [B2](B2.jsonl) | 7,013,888 | 1,814,280 / 1,828,400 | 214.2 ms |
| [A2](A2.jsonl) | 6,958,592 | 2,023,272 / 1,807,900 | 180.6 ms |

All four launches passed pin verification, 10/10 drift and 7/7 API checks.
[Startup evidence](startup.json) includes the observed launcher health log
and original matrix hashes. Published manifests hash the two boot IDs.
Memory traces record UTC time and head and worker MemFree in KiB.

All 80 prefill cases were cold. The 120 decodes completed 200 tokens each.
Input hashes matched across all launches. Concurrency eight queued behind
four slots. Both aggregate and per-position speculative counter deltas
reconciled. No prefill, aggregate decode or acceptance point lost over
2% in both orders.

Median changes across cases, comparing the two B runs with the two A runs,
were +0.50% for per-request prefill tokens per second, +0.54% for aggregate
decode tokens per second, +0.27% for mean acceptance length and +0.39% for
draft acceptance rate. Treat these as small differences within run variation.

**Latency caveat.** The median change in per-stream p99 event gap was −0.13%.
The c4 prose gap rose 17.41% across the pair means, with increases in both
orders. The c8 code gap fell 15.80%. A streamed event can contain multiple
tokens. The gate recorded this measure separately from throughput and
acceptance. Recheck c4 prose in the next performance window.

## Production recovery

Restored the original disk stores, verified the B file hashes and restarted
through the production owner. All 3,644 available records joined on each rank.
The first attempt reached 6,974,464 KV tokens, API 7/7 and drift 10/10.
Native loopback and the head's tailnet listener both reported awake health.
The watchdog reported healthy and the proxy was active. Neither the environment
nor the production pins changed. No admin route was exercised or filtered here.
