# Warm restart after prefix-cache writes

**Decision on 2026-12-12 — retain the previous start script.** Removing the unavailable
sudo helper cleared both warnings. Only one of two candidate starts reached the
required 99–101% of the 7,125,504-token cold-boot pool. Both controls also missed
that band. This experiment does not show that the unavailable helper improves
memory or that removing its calls causes a regression.

| Start | Pre-sizing Cached KiB, head / worker | First pool | vs cold | API | Helper warnings |
|---|---:|---:|---:|---:|---:|
| A0 watchdog heal | 3,351,336 / 3,319,476 | 6,990,336 | −1.90% | 7/7 | 2 |
| A1 control | 3,002,280 / 4,353,384 | 6,998,016 | −1.79% | 7/7 | 2 |
| B1 candidate | 4,380,356 / 4,992,776 | 7,069,696 | −0.78% | 7/7 | 0 |
| B2 candidate | 3,468,780 / 4,675,236 | 7,022,080 | −1.45% | 7/7 | 0 |
| A2 control | 4,139,176 / 4,363,780 | 7,013,888 | −1.57% | 7/7 | 2 |

The [registered gate](gate.txt) preceded A0. After 262,144 cold prompt tokens,
both ranks stopped cleanly under maintenance. With the owner active and periodic
timer stopped, two manual watchdog ticks recorded observe and try_restart.
The warm restart passed without a reboot or retry. The [comparison plan](plan.txt)
then froze the two start scripts. [Registration times](registered) are UTC.
The original cache was set aside on both ranks, with a new empty cache at the
same path for each measurement. The warm workload before each stop ran on the
preceding server. The directory changes did not release cached file pages.
The owner subsequently approved retaining the successful validation and
watchdog updates common to both arms.

## Speed and memory

All four matrices used client d5e8929. Each contains 20 prefill cases, all cold,
and 8 decode batches, each request completing 200 tokens. Input hashes matched
across arms. The slot cap was four, including at concurrency eight. Compare
the mean of the two B repetitions to the mean of the two A repetitions for
each matched case. The table gives the median of those percentage changes.

| Measure | Median change |
|---|---:|
| Mean per-request prefill tokens / TTFT | −0.15% |
| Aggregate decode tokens / wall second | +0.17% |
| Mean acceptance length | +0.05% |
| Draft acceptance rate | +0.07% |
| Mean of per-stream p99 output-event gaps | −0.52% |

Per-case changes included −2.87% for 16k at c1 and −2.10% for code decode
at c4. Code draft acceptance at c4 also moved by −2.97%. Two launches per
arm provide little evidence about causes. The pool requirement independently
decides the outcome. The minimum sampled MemFree across both hosts was
1,806,596 KiB, above 1,572,864 KiB. Sampling was approximately every five
seconds. An output event can contain multiple tokens.

## Evidence

[Startup observations](startup.json) include pre-sizing memory and API results.
Each matrix starts with the arm manifest, including the device-read samples,
boot-relative relaunch count, core and binary, ABI, wire layout and buddyinfo.
Boot and invocation IDs are hashed in the published files. Original matrix
digests are in the startup observations. The text memory traces are UTC time,
head KiB and worker KiB. The populate receipts describe the cache workload.
The [archived candidate diff](no-helper.patch) reproduces the only runtime
change between A and B against a6eb8d6. It is excluded from startup.

The restored production cache joined 3,780 records per rank. Both production
pins and the unchanged ledger matched their snapshots. The owner reached
7,022,080 tokens and passed 7/7 on its first attempt. The proxy and timer
were active, and runtime drift matched all ten tracked files.
