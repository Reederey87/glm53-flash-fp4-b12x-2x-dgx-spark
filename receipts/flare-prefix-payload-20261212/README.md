# Retaining the first checkpoint pages on warm restart

**Rejected on 2026-12-12.** Neither candidate start reached 99–101% of
7,125,504 KV tokens. Four-request prose decode also regressed by over 2% in
both comparisons. Keep the production scripts from 8f4680f.

The [registered gate](gate.txt) tested [one change](payload-only.patch)
to the idle startup phase. Replace the calls to an absent privileged helper
with file advice that skips the first 64 KiB of each eligible prefix record.
Selene reads metadata from the front of a file while scanning the disk store
(`selene/src/shared/record.rs` at `571a4471`). This is a heuristic. Packed
directories can exceed 64 KiB. Advice does not change the record layout.

## Offline observations

Both Sparks passed four file tests. On a synthetic 4 MiB file the first
16 pages stayed resident on each host. The kernel kept 2 MiB in total,
so the requested range alone cannot tell us how much memory was freed.
On the inactive 155-record store from the preceding test, 115 files per
rank exceeded 64 KiB. The worker went from 2,568,183,808 bytes resident to
1,310,720. The head had zero before and after. Metadata hashes were stable.
The live production store was excluded from this offline check.

## Matched results

| Launch | First KV | vs cold | c4 prose tok/s | Mean c4 prose p99 event gap |
|---|---:|---:|---:|---:|
| [A1](A1.jsonl) | 6,966,272 | −2.23% | 74.44 | 183.0 ms |
| [B1](B1.jsonl) | 6,974,464 | −2.12% | 72.78 | 198.3 ms |
| [B2](B2.jsonl) | 6,990,336 | −1.90% | 69.54 | 182.1 ms |
| [A2](A2.jsonl) | 6,966,272 | −2.23% | 71.82 | 183.4 ms |

Each B start advised 121 files per rank at offset 65,536 with zero errors
and no privileged-helper warnings. Prior file metadata remained stable.
[Startup evidence](startup.json) records per-rank memory immediately before
dispatch, pool size, advice counts and all seven API checks. All launches
passed pin and runtime file verification. Each preceding server processed
262,144 cold tokens before shutdown. The previous test records were placed
under a separate directory inside the disk store, outside the namespace
used for cache hits. Production records were stored separately.

All 80 prefill points were cold. Input hashes matched at every point.
All 120 decodes completed 200 tokens with a four-slot cap, including at
concurrency eight. The lowest sampled MemFree was 1,810,612 KiB.
Aggregate and per-position speculative deltas reconciled. Traces show UTC
timestamps and free KiB on the head and worker. Published manifests hash
boot IDs. Startup records retain the original JSONL digests.

Across cases the median changes in matched means were −0.70% in per-request
prefill tokens per second, −0.98% in aggregate decode tokens per second,
0% in acceptance length and draft acceptance rate, and +1.76% in p99 event
gap. Four-request prose lost 2.22% and 3.18% in throughput. Its p99 event
gap increased 3.82% across the means. These data do not establish why
performance varied. The strict health checks from #33 were active throughout.

## Recovery

The approved kit and original stores were restored on both nodes. Startup
joined all 3,621 available records per rank and reached 6,990,336 KV tokens
on its first attempt. Both pins matched, all seven smoke checks passed and
all ten runtime files matched. The watchdog and proxy were healthy.
[Replay](restore-verify.json) accounted for five NVMe restores and 262,144
reused tokens. The 128k prompt hit 100% with 0.439 s TTFT and the original
output hash. Each 33,280-token follow-up reused 32,768 tokens.
