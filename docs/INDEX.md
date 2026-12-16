# Documentation Index

Separates active operational runbooks from reference benchmarks and historical qualification records.

## Active Operations & Runbooks
- [00-architecture.md](00-architecture.md) — Cluster topology (2× DGX Spark GB10 / SM121, dual-rail ConnectX-7 RoCEv2), unified memory, and serving stack architecture.
- [02-runbook.md](02-runbook.md) — Day-to-day operations, startup, stop, health checks, and recovery commands.
- [07-flare-candidate.md](07-flare-candidate.md) — Native Flare candidate preparation, signing, pinning, and serving contract.
- [63-production-pause-checkpoint.md](63-production-pause-checkpoint.md) — Production ownership checkpoint, pinned artifacts, and qualification status.
- [64-b12x-rollback-runbook.md](64-b12x-rollback-runbook.md) — Rollback to the legacy vLLM-B12X service, which runs from `/home/nvidia/b12x` on the head (its files left this repository on 2026-12-16).
- [65-tps-regression-ac-cycle.md](65-tps-regression-ac-cycle.md) — Observed GB10 post-uptime TPS decay and AC power-cycle remediation (monitored passively by `flare_watchdog.py`).
- [66-context-retrieval-1m.md](66-context-retrieval-1m.md) — 1M-context retrieval qualification methodology (`979,581` tokens, 200 decoys, multi-depth + multi-query).
- [67-tailscale-client-access.md](67-tailscale-client-access.md) — Direct tailnet proxy (`:8000`) and SSH tunnel client access guide.

## Reference & Evaluation
- [01-qualification.md](01-qualification.md) — Precision, quantization (`W4A16` NVFP4-CSF + `A4` prefill), and qualification criteria.
- [03-gate.md](03-gate.md) — Pre-registered A/B gate definitions and speed smoke protocol.
- [04-reasoning.md](04-reasoning.md) — Native reasoning effort template behavior (omitted=`Max`, `low`, `high`, `max`).
- [06-alternatives.md](06-alternatives.md) — Same-checkpoint engine comparison across Flare, vLLM-B12X, and TensorFold.
- [68-dfly2-b6-offline-gate.md](68-dfly2-b6-offline-gate.md) — Offline feasibility, exact TP2 unified-memory budget, and upstream blockers for `AngelSlim/GLM-5.3-Flash-DFly2-B6` speculative drafting.

- [69-flare-vision-export-audit.md](69-flare-vision-export-audit.md) — Export controls and worker prerequisites for image input.
- [70-coco128-vision-smoke.md](70-coco128-vision-smoke.md) — COCO128 caption and question smoke for the image path.

## Historical Qualification & Investigation Records (Nov 2026)
- `08-flare-build-window.md` through `20-flare-native-trace-gate.md` — Initial Flare build, export, precision audit, scale audits, and native scheduler patch gates.
- `21-*` through `53-*` — Layer-by-layer numerical verification, MTP replay diagnostics, ABBA mixed-load experiments, and paired generation setup.
- `54-fractional-reserve-capacity-window.md` through `62-complete-mtp-replay-result.md` — Reserve sizing, ABBA native trace diagnosis, serialization fixes, warmup proposal, and 5/5 full MTP replay qualification.
- `gates/` — Archived machine-readable gate specs.

## Archived Evidence
The November qualification harnesses (`qualification/`), finished window receipts, the legacy vLLM-B12X launch path and the ABBA comparison tooling were removed on 2026-12-16. The documents above keep the explanations and results; their links to removed files point at the [`archive/pre-housekeeping-20261216`](https://github.com/Reederey87/glm53-flash-fp4-b12x-2x-dgx-spark/tree/archive/pre-housekeeping-20261216) tag, and older links point at the commit that last held them.
