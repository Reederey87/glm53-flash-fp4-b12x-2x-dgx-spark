# Text-only production smoke on 2026-12-13

**Operational smoke passed. Image serving remains unqualified.** The incumbent
binary arm `f754cd21` and core `61367345` ran with the [current production
settings](../README.md#active-deployment-identity). The [startup trial](../flare-unprivileged-start-20261213/README.md)
missed its 6,800,000-token gate. After the wrapper rollback this invocation
still held 6,735,872 tokens. The benchmark did not trigger a restart.

## Evidence

- [Registered scope](live-text-plan.txt), owner invocation `a7de4a53f78c4f409003c287b0a750e5`,
  15:00:29–16:22:37 UTC. One warmup, three repetitions with seed 2026121301.
  The first monitor launch failed before issuing traffic. The corrected
  monitor completed on this invocation.
- [Raw requests and batch deltas](live-text.jsonl), SHA-256
  `81f5c930f821d7ba01bc26994e852336815fa102712553c3b1d48a53c66e58a7`.
  `flare_compare.load` validated all 84 batches, 225 cold prefill requests
  and 90 decodes. The HTTP deltas were 226 completions including warmup and
  90 chats. The server emitted 18,233 tokens including 8 warmup tokens,
  225 prefill probes and 18,000 decode tokens. No cancellations during timing.
- [Memory samples](live-text.kib), columns UTC epoch, head KiB and worker KiB.
  Minimum MemFree across 1,456 samples was 1,849,232 / 1,805,792 KiB,
  above 1,572,864 KiB. The monitor also checked health and owner identity.
- Both production pins verified after load. [Runtime drift](drift.json) was
  10/10 matched against deployed revision `1e1a227`. Both ranks, owner,
  proxy and watchdog active. Native health returned ok. The subsequent API
  smoke passed identity, sampling, template, tools, structured output, prefix
  reuse and cancellation recovery (7/7). Head receipt
  `local/vision-074-20261213/post-smoke.json`, SHA-256
  `65fc3ec4da1e8a487fa6da52ed562e40383aa87f6c3e566bc891378aacc008ef`.
- The isolated image client at `53e0238` passed 9/9 tests on each Spark with
  the existing Pillow 12.3.0. The head rejected the incumbent's text-only
  model card before image submission. No image was served or scored.
  A matched release test needs fresh control measurements in its own window.

## Cold prefill

Prompt tokens divided by client time to first output, including queuing.
Each cell is the median of three within-batch medians in tokens/s.

| Concurrency | Slots | 8192 | 16384 | 32768 | 65536 | 131072 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 4 | 2,516.9 | 2,508.5 | 2,500.7 | 2,448.4 | 2,445.9 |
| 2 | 4 | 1,470.0 | 1,344.2 | 1,288.6 | 1,269.7 | 1,233.2 |
| 4 | 4 | 779.5 | 690.4 | 649.7 | 633.8 | 618.6 |
| 8 | 4 | 504.6 | 485.5 | 470.8 | 466.0 | 457.5 |

## Decode

Medians of three batches at each point. Aggregate tokens/s uses batch wall
time. The last two columns use each batch's counter deltas. Mean accepted
length is 1 + accepted / drafts. Draft acceptance is accepted / drafted
tokens. The three per-position counts in the raw receipt reconcile to each
batch total. All 90 outputs reached the full budget.

| Concurrency | Slots | Task | Tokens per request | Aggregate tokens/s | Mean length | Draft acceptance |
| ---: | ---: | --- | ---: | ---: | ---: | ---: |
| 1 | 4 | prose | 200 | 38.36 | 2.803 | 60.95% |
| 1 | 4 | code | 200 | 37.18 | 2.726 | 58.33% |
| 2 | 4 | prose | 200 | 53.76 | 2.816 | 61.15% |
| 2 | 4 | code | 200 | 55.58 | 2.919 | 64.44% |
| 4 | 4 | prose | 200 | 71.73 | 2.757 | 59.32% |
| 4 | 4 | code | 200 | 72.38 | 2.915 | 64.15% |
| 8 | 4 | prose | 200 | 70.15 | 2.794 | 60.36% |
| 8 | 4 | code | 200 | 74.13 | 2.974 | 66.25% |
