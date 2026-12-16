# Vision impact evaluation, 2026-12-15 to 2026-12-16

Diagnostic only: production stayed on control C between and after every window.
Pre-registration, amendments and records: [`gate.txt`](gate.txt). Paired analysis
scripts and per-arm receipts: [`w2a/`](w2a/). Image-phase receipts: [`w2b/`](w2b/)
(`attempt1`, `rerun`, `final`).

**Outcome: not adopted.** Text speed was not neutral, and a 4K image stalled
concurrent text for 5.2 s, beyond the 3 s bound.

## Setup

- **T:** the stack-074 text-only core `72492bb1`.
- **V:** the same export with vision on, core `145bf73d`.
- **Shared controls:** both arms run native arm P `6e5067a9` (stock Flare v0.7.4,
  uncapped). Both cores carry the same seven pinned export fixes (gate A1–A5).
- **Export:** both cores exported on the fifth attempt (gate A7). The vision core adds
  0.84–0.88 GB of device memory per rank.

## Text serving cost (window 2a, T V V T; gate A8)

| Metric | T | V | Gate classification |
|---|---|---|---|
| KV pool | 6.98M / 6.90M | 6.51M / 6.53M | −6.1%, inside the −4..−12% estimate |
| Lowest post-load MemFree | 3.32 GiB | 3.37 GiB | no V rank below 1.5 GiB |
| Prefill, 64k–128k and c2–c8 | — | −2..−4% | not neutral (19 of 28 points outside ±2%) |
| Robust losses (both pairs below −2%) | — | c1 128k prefill; c8 decode, code and prose | — |
| MTP acceptance | — | no point below −2 pp in both pairs | within −2 pp |
| Decode stall p99 under mixed load | 0.960 s | 0.653 s | V lower |

**Caveat:** T and V were each tuned by their own export. Part of the speed delta may
come from kernel selection rather than vision.

## Image function (window 2b, final run; gate A15)

| Check | Result |
|---|---|
| Solo, four 1080p images | passed; replies identical across runs at batch 1 |
| Concurrent queue | passed; replies differ from solo at batch 4 (A9, A10) |
| Refusals | passed: URLs, invalid data and bare image token 400; oversized body 413 |
| Formats PNG, JPEG, WEBP, GIF × 1 and 4 | passed (361 / 1,444 image tokens) |
| TTFT ladder, unloaded, 512² / 1024×768 / 1080p / 4K | 0.79 / 2.51 / 3.38 / 7.61 s (361 / 1,036 / 2,691 / 7,973 image tokens) |
| Interference, 1024×768 | text gap p99 0.43 s ≤ 1.11 s: **pass** |
| Interference, 4K | worst text gap 5.23 s > 3 s: **fail** |
| Windows, replay, COCO128 | not run |

The 4K stall is measured on the uncapped arm P, which has no mixed-prefill cap. A
capped v0.7.4 vision binary does not exist yet.
