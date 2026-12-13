# Unprivileged owner startup on 2026-12-13

**Rejected.** On the first [registered](gate.txt) start the owner allocated 6,735,872 tokens. The minimum was 6,800,000. One observation cannot establish why capacity moved. Both previously configured privileged calls had failed on the prior boot. The helpers were absent on both hosts before staging.

| Observation | Result |
| --- | --- |
| Before | 6,990,336 tokens, API 7/7 in the owner's environment |
| Candidate | `fb71e26`, owner invocation `a7de4a53f78c4f409003c287b0a750e5`, no retry |
| Pre-sizing MemFree KiB, head / worker | 120,306,816 / 118,290,204 |
| Pre-sizing MemAvailable KiB, head / worker | 120,024,748 / 119,075,680 |
| Cache | 13,156 pages × 512 tokens, 261 shared snapshot slots, 2,154/2,154 records joined |
| Health | API 7/7, zero flush warnings, watchdog healthy, proxy active, [10/10 drift](drift.json) |

Both ranks kept the same accepted core, native arm, ledger and production pin. The test also exercised the text defaults from #37. The initial ad hoc baseline smoke used system Python and failed the template dependency check. Running in the owner's existing Flare environment passed all seven checks.

Restored [the six prior files](control.sha256) by atomic rename after the startup script exited. Reverified both production pins, 10/10 drift against `1e1a227`, active owner, watchdog, proxy and healthy API. The running native processes retained the observed pool. No second startup or speed comparison. Per-host snapshots and head journal are under `local/vision-074-20261213/startup/`.
