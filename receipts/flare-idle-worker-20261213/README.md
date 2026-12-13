# No-sudo startup qualification on 2026-12-13

**Passed on the first start.** The owner allocated [6,990,336 KV tokens](pool.txt)
(13,653 × 512), 190,336 above the [registered minimum](gate.txt) and 254,464
above [the earlier attempt](../flare-unprivileged-start-20261213/README.md).
Both attempts launched the same text stack. A single repeat cannot isolate the
effect of worker memory on capacity.

## Worker headroom

The idle worker's WirePlumber service ran under the cluster user. We restarted
that user unit once after checking the PipeWire graph. The service returned
active with a new invocation. PipeWire kept the same invocation. No system
services or persistent settings changed.

| Worker observation (UTC) | Media streams | WirePlumber RssAnon KiB | MemFree KiB | MemAvailable KiB |
| --- | ---: | ---: | ---: | ---: |
| 21:19:46 before | 0 | 706,496 | 2,106,936 | 3,265,532 |
| 21:19:51 after | 0 | 3,216 | 2,793,936 | 3,953,748 |

Anonymous resident memory fell by 686.8 MiB. BlueZ profile registration
errors (`org.bluez.Error.NotPermitted`) resumed. The cause of memory growth
remains open. This was a one-time intervention, excluded from the launcher.

## Startup and rollback

- Snapshots and [control hashes](control.sha256) on both ranks precede the
  switch. The privileged helper remained absent on both hosts. We used no
  sudo. File advice and the two-node free and available memory checks stayed
  in place.
- We staged [six files](candidate.sha256) from
  `fb71e2639811528456e584b970d1cc676809f497` by atomic rename. These include
  the text defaults from #37. The kit's startup script at `d1c9dde` is
  byte-identical to the tested script. Later preparation code stayed off
  the cluster's serving path.
- [Owner window](window.log) from 21:20:45 to 21:22:35 UTC, invocation
  `4e71cb53649c488aaaff71cfe3936fa4`. Both old ranks exited with code 0.
  The owner started once, with zero retries and zero cache-flush warnings.
  Both native command lines matched the launch logs and both production
  pins verified. Arm `f754cd21`, binary `9589d250`, core `61367345` and
  both environment ledgers stayed unchanged.
- Before sizing, head / worker MemFree was 120,492,336 / 118,670,456 KiB
  and MemAvailable was 119,945,032 / 119,841,356 KiB. The cluster allocated
  271 shared snapshot slots and joined 1,964 of 1,964 prefix records.
- [API smoke](smoke-checks.json) passed all seven checks. The full head
  receipt SHA-256 is `042d19cd8aeb4683ca5bfb8f9c366bf651dd87df252daee79e7cbcec3a7d85f9`.
  [Drift](drift.json) matched all ten files against `fb71e26` on both ranks.
  The proxy was active, the watchdog timer was restored and health was OK.
- Both hosts retain the snapshots under
  `local/vision-074-20261213/idle-worker-retest/before/` in the runtime tree.
  Rollback restores the six control files atomically after owner startup has
  exited, then verifies both pins and drift against `1e1a227`.

## Text smoke after startup

The [operational smoke](live-text-plan.txt) ran from 21:24:50 to 22:48:05 UTC
on the same invocation. One warmup preceded three repetitions with seed
2026121303. The [previous smoke](../flare-vision-text-control-20261213/README.md)
used a different prompt seed. Some medians were lower here, including c1
prose at 37.06 versus 38.36 tokens/s. These runs cannot establish a speed
change. A paired release comparison requires matched prompts and controls.

- [Raw benchmark](live-text.jsonl), SHA-256
  `39c44da3939aea7faa0f1c9da69326b2042d6ee594d4a07e79345b3ee0d59926`.
  `flare_compare.load` validated 84 batches covering 225 cold prefills
  and 90 full 200-token decodes. The three draft positions reconcile
  with the totals in each decode batch.
- Server deltas were 226 completions including warmup, 90 chats and
  18,233 output tokens. No failed or cancelled requests during timing.
- [Memory](live-text.kib) records epoch seconds, head KiB and worker KiB.
  Minimum MemFree over 1,475 samples was 1,917,360 / 1,953,472 KiB, above
  1,572,864 KiB. Health and owner identity checks passed throughout.
- At 22:48:13 UTC the worker's WirePlumber RssAnon reached 26,328 KiB.
  Registration errors continued. No further intervention.
- After load, both rank pins and command lines verified, drift matched
  10/10, the pool held 6,990,336 tokens and the watchdog reported healthy.
  The separate post-load API smoke passed 7/7 with the same receipt
  digest as startup. Image input remains unqualified.

### Cold prefill

Each cell reports the median over three batches of the median request
rate in tokens/s. The rate is prompt length divided by time to first
output, including queue time.

| Concurrency | Slots | 8192 | 16384 | 32768 | 65536 | 131072 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 4 | 2,401.1 | 2,511.1 | 2,504.1 | 2,470.2 | 2,434.1 |
| 2 | 4 | 1,422.0 | 1,318.9 | 1,282.0 | 1,252.6 | 1,223.3 |
| 4 | 4 | 770.5 | 672.6 | 643.7 | 627.6 | 611.4 |
| 8 | 4 | 493.7 | 467.4 | 463.0 | 458.5 | 451.8 |

### Decode

Medians over three batches. Aggregate throughput uses batch wall time.
Each batch uses its own counter deltas for mean acceptance length
(1 + accepted / drafts) and draft acceptance (accepted / drafted tokens).

| Concurrency | Slots | Task | Tokens per request | Aggregate tokens/s | Mean length | Draft acceptance |
| ---: | ---: | --- | ---: | ---: | ---: | ---: |
| 1 | 4 | prose | 200 | 37.06 | 2.712 | 57.08% |
| 1 | 4 | code | 200 | 36.16 | 2.653 | 56.11% |
| 2 | 4 | prose | 200 | 52.04 | 2.738 | 58.88% |
| 2 | 4 | code | 200 | 53.95 | 2.870 | 62.93% |
| 4 | 4 | prose | 200 | 69.08 | 2.692 | 56.96% |
| 4 | 4 | code | 200 | 74.42 | 3.054 | 68.81% |
| 8 | 4 | prose | 200 | 69.92 | 2.760 | 59.22% |
| 8 | 4 | code | 200 | 72.07 | 2.921 | 64.63% |
