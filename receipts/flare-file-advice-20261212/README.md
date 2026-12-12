# Targeted prefix-cache page release, 2026-12-12

**Rejected on the repeated c1 code decode gate.** Both candidate starts reached
the pool band. Both code measurements at concurrency one lost more than 2%
against their matched controls. Retain the original startup path.

The [registered gate](gate.txt) fixed an ABBA comparison. The [candidate](targeted-advice.patch)
replaced unavailable global flush calls with unprivileged file advice on completed
prefix records. A separate offline check on 155 inactive records per host reduced
worker page residency from 3,456,843,776 bytes to zero in 0.139 seconds. Head
residency was already zero. File metadata matched before and after.

## First attempts

| Launch | Cached KiB before sizing, head / worker | Pool | Change vs cold | c1 code tok/s | c1 code p99 event gap |
|---|---:|---:|---:|---:|---:|
| A1 | 2,872,876 / 3,131,164 | 7,006,208 | −1.67% | 37.855 | 71.1 ms |
| B1 | 1,430,048 / 1,773,768 | 7,164,928 | +0.55% | 36.335 | 90.3 ms |
| B2 | 1,163,296 / 1,821,004 | 7,180,800 | +0.78% | 36.590 | 86.5 ms |
| A2 | 2,619,648 / 4,477,292 | 7,053,824 | −1.01% | 37.692 | 71.8 ms |

Each B launch advised 161 completed files per rank. The prior test directory was
inside the configured disk tree, outside the namespace scanned for cache hits.
The previous files' metadata matched on each rank after startup. The original
production cache was stored separately for the duration of the window.

All four starts passed both pins, 10/10 drift checks and 7/7 API checks.
The lowest MemFree sample was 1,806,216 KiB, above the 1,572,864 KiB floor.
The [startup summary](startup.json) includes both file-advice reports and
the hashes of original matrix files. Published manifests hash boot IDs.

## Matched comparison

All 80 prefill points were cold. The 120 decode requests completed 200 tokens
each. Input hashes matched at each case. Four slots applied throughout,
including at concurrency eight. Aggregate decode uses completion tokens per
batch wall second. The c1 code output hash was identical on all four launches.
B1 vs A1 lost 4.01% and B2 vs A2 lost 2.93%. The measurements establish the
gate outcome. They do not isolate the physical cause of the slowdown.

Median case changes, comparing the mean of B1 and B2 against the mean of
A1 and A2, were −0.47% for per-request prefill tokens / TTFT, +0.07% for
aggregate decode, +0.18% for mean acceptance length, +0.19% for acceptance
rate and −0.48% for mean per-stream p99 event gap. An event may contain
multiple tokens. The JSONL files retain per-request results and both ranks'
pre-launch evidence. Each memory trace gives UTC time and head/worker KiB.

Production recovery joined 3,786 records per rank, reached 6,990,336 KV tokens on the first attempt and passed API 7/7, drift 10/10 and health. The proxy and timer were active.
