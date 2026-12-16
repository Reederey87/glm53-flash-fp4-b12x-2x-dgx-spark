# Changelog

## 2026-12-16: Repository housekeeping

- Tagged the prior tip as [`archive/pre-housekeeping-20261216`](https://github.com/Reederey87/glm53-flash-fp4-b12x-2x-dgx-spark/tree/archive/pre-housekeeping-20261216), then removed files that no open work needs (328 files):
  - the legacy vLLM-B12X launch path: `launch.sh`, the vLLM recipe, 12 scripts and the 4 `vllm-b12x*` units. The rollback service still runs from `/home/nvidia/b12x` on the head;
  - the November qualification harnesses and window scripts under `qualification/`, plus `flare_qualify.sh` and its unit. Kept the two patches that rollback-arm verification checks by digest and the archived patch `patches/MANIFEST.json` catalogs;
  - the finished ABBA comparison tool, the workload-trace analyzer test and their fixtures;
  - the superseded 2026-11-16 decision record;
  - the receipts of finished windows. Kept the v0.7.4 source pins and the arm P build receipt.
- Kept every document. Links to removed files now point at the archive tag; 27 links that had been broken since #26 now point at the commit that last held their files.
- README: corrected the KV pool range and the 1M-context claim (4 serving slots), added a status section, replaced the missing `flare_doctor.py` with `flare_candidate.py preflight`, used `uv` in commands and updated the rollback, layout and credits sections. CREDITS and NOTICE now list the vLLM-B12X path as historical.
- 196 offline tests pass.

## 2026-12-02 — PR #26: Production provenance lock-in, repository housekeeping, and `README.md` rewrite

- **Production provenance & reboot persistence (live 2× DGX Spark cluster):**
  - Updated `local/production-decision.json` and `local/production-pin.json` on both nodes (with `.bak-20261116` snapshots) to record exact Dec 2 production digests (`arm f754cd21`, `binary_sha256 9589d250`, `core 61367345`, `core_primary_sha256 4efbb28c`, `mixed_prefill_max_tokens=512`, `observed_kv_tokens=6,879,232`) and added `recipes/flare-production-decision-20261202.json`.
  - Synced `systemd/` units on both nodes and verified automatic reboot startup: `Linger=yes` on head & worker, `b12x-flare-production.service`, `b12x-flare-production-watchdog.timer`, and `b12x-flare-tailscale.service` all `enabled` and `active` (legacy `vllm-b12x.*` disabled), `flare_production.py verify` passing on ranks 0 & 1, `flare_watchdog.py` returning `healthy`, and both `:8001` and tailnet `:8000` endpoints healthy.
- **Repository housekeeping & easy deployment:**
  - Pruned `receipts/` from ~1,000 stale/superseded files down to only the **19 current production receipt files** (`flare-s10-mixed-20261202/`, `flare-s9-rowshard-20261202/`, `flare-s2b-compression-20261201/cpu/`, and `flare-s6-cp-20261201/capacity-stress-2x1m-s6-cp.jsonl`), indexed by `receipts/README.md`.
  - Relocated the 9 parser unit-test `.jsonl` fixtures into `tests/fixtures/` so all `155/155` unit tests remain green; preserved all `docs/`; removed obsolete `.review-mtp3.txt` and added `.DS_Store` to `.gitignore`.
  - Rewrote `env.example` for the active Flare production `.env` schema and updated `docs/02-runbook.md` header for the Dec 2 release.
  - Rewrote `README.md` with complete receipt-backed performance tables, clear kit benefits, and an end-to-end Quick-Start deployment guide.

## 2026-12-02 — PR #25: Decode-aware mixed prefill chunk cap (`--scheduler-mixed-prefill-max-tokens`) adopted (−59% mixed p99 ITL, −73% max ITL)

- Added surgical Helios/CLI patch `patches/flare-mixed-prefill-cap.patch` (registered in `patches/MANIFEST.json`, verified via SHA-256 in `scripts/flare_run.py`) and `.env` knob `FLARE_SCHEDULER_MIXED_PREFILL_MAX_TOKENS` in `scripts/flare_config.py` / `scripts/flare_candidate.py`.
- The cap activates **only** when `has_active_decoders()` is true (limiting prefill/refresh catalog capacities and disabling two-frame nonterminal prefill stacking while decoders wait), leaving pure prefill and pure decode completely unchanged (`407/407` Helios scheduler + `213/213` `flare-cli` Rust tests + `155/155` Python kit tests passing).
- **3-way cluster A/B (`flare_mixed_bench.py --policy balanced --reps 3` on core `61367345`):**
  - **Uncapped (`571a4471`):** `decode_overlap` p99 ITL `1,430.1 / 1,430.2 ms`, max ITL `2,576.3 / 2,575.9 ms`, `8–11` pauses `>1 s`, `short/long` TTFT `3.45 / 28.49 s`.
  - **`cap=1024`:** p99 ITL `759.0 / 758.9 ms` (**−46.9%**), max ITL `822.9 / 802.1 ms` (**−68.5%**), `0–1` pauses `>1 s`, `short/long` TTFT `7.90 / 39.93 s`.
  - **`cap=512` (Adopted):** p99 ITL **`586.9 / 584.7 ms` (−59.0% / −59.1%)**, max ITL **`689.3 / 688.9 ms` (−73.2%)**, `decode1` elapsed **`28.86 s` (−16.5%)**, `unequal_burst 4k` **`1.73 s`** (`128k` `72.25 s`), pure decode `44.32 / 86.33 / 162.08 / 160.16 tok/s`, pure cold prefill `8k–128k` `2,425–2,528 tok/s`, KV pool `6,879,232`, API `7/7` passed. Operator can switch between `512`, `1024`, and `off` via append-only `.env` with no rebuild.

## 2026-12-02 — PR #24: Row-sharded prefill & ZeRO-3 RoCE attention (`--row-shard-prefill --row-shard-attention`) adopted (~6.90–7.18M GPU KV pool)

- Re-exported and adopted signed TP2 context-parallel row-sharded core `61367345` (`gb10-tp2-202612020406`, `page_tokens=512`, `context_parallel=true`, `row_shard_prefill=true`, `row_shard_attention=true`, `hyperflare-recipes@339ca580` + `flare@571a4471` + `flashinfer@e34540cc7`, device `84.79 / 84.65 GiB` — `0.67 GiB/rank` lighter than §6 CP).
- **Physical GPU KV pool:** **`7,180,800`** (Boot 1) and **`6,902,784`** (Boot 2) tokens (`+302K–453K` over §6 CP, **2.02×** non-CP §5, **3.07×** original 2.34M; graceful exit-0 on both ranks).
- **Cold prefill breakthrough:** **18/20 wins vs §6 CP** (`+5.4%` to `+7.9%` across `c4/c8` & `c2 32k–128k`) and **15/20 wins vs non-CP §5** (`128k`: `c1 2,352.3`, `c2 2,434.6`, `c4 2,416.7`, `c8 2,419.7 tok/s`), completely eliminating the CP prefill tax while cutting cold **980k exact retrieval** to **`466.443 s`** (`2,100.0 tok/s`, **−28.1 s** vs §6 CP, **−41.2 s** vs non-CP §5).
- **Quality & decode:** 100-item public generation corpus `44/50` (64-tok) & **`49/50`** (1024-tok, 0 exhausted); `decode_bench.py` c1/c2/c4/c8 `42.88 / 85.39 / 161.17 (+2.3% vs §6) / 159.93 tok/s`; `agent-cohort` `99.05%` follow-up cache hit (`0.210 s` median TTFT, `92.1 ms` max p99 ITL); API `7/7` passed.
- Promoted `"row_shard_prefill": true` and `"row_shard_attention": true` in `recipes/flare-glm53.json` and refined `incumbent_serving_state(..., include_flare_owner=...)` in `scripts/flare_candidate.py`/`scripts/flare_run.py` so `serve` does not self-block on `b12x-flare-production.service` (`155/155` tests pass).

## 2026-12-02 — PR #23: Rebase qualification & preflight controllers onto `b12x-flare-production.service`

- Rebased `scripts/flare_candidate.py`, `scripts/flare_lifecycle.py`, `scripts/flare_scale_audit.py`, and `scripts/flare_qualify.sh` so preflight and qualification preconditions protect the active `b12x-flare-production.service` / `b12x-flare@<rank>.service` owner (while retaining legacy `vllm-b12x.service` guards) and accept `b12x-flare-production-watchdog.timer`.
- Added unit tests in `tests/test_flare_candidate.py`, `tests/test_flare_lifecycle.py`, and `tests/test_flare_scale_audit.py` (`155/155` passing).

## 2026-12-02 — PR #22: DFly2-B6 offline feasibility & TP2 memory gate (`docs/68-dfly2-b6-offline-gate.md`)

- Completed the Step 1 offline feasibility, exact safetensors byte budget, and upstream source audit for `AngelSlim/GLM-5.3-Flash-DFly2-B6` on 2× DGX Spark GB10 TP2 (`docs/68-dfly2-b6-offline-gate.md`, indexed in `docs/INDEX.md`).
- Proved that BF16 (`−28.8%` net KV) and online MXFP8 (`−5.6%` net KV) fail the KV-neutrality gate on 121 GiB GB10 because `93.4%` (`18.00 GiB`) of the drafter is unquantized BF16 MoE experts, whereas NVFP4/MXFP4 expert quantization (`~3.03 GiB/rank`) passes (`+4.3%` net KV, `~7.02M` tokens). Parked with explicit re-entry criteria pending NVFP4/MXFP4 drafter weights and upstream `hyperflare-recipes` `glm53` DFly2 support.

## 2026-12-02 — PR #21: Context-Parallel (`--context-parallel`) TP2 core adopted (~6.73–6.88M GPU KV tokens)

- Re-exported and adopted signed TP2 context-parallel core `06963cac` (`gb10-tp2-202612020214`, `page_tokens=512`, `context_parallel=true`, `hyperflare-recipes@339ca580` + `flare@571a4471` + `flashinfer@e34540cc7`, device `85.46 / 85.32 GiB`).
- **Physical GPU KV pool:** **6,728,192 / 6,879,232 / 6,775,808 tokens** across 3/3 cold starts (+89.5% to +93.7% vs non-CP §5, +187% to +194% vs original 2.34M; `MemFree` 5.4–6.1 GiB head / 4.2–4.8 GiB worker; graceful exit-0 on both ranks).
- **1M-scale concurrency & retrieval:** Passed two concurrent **1,000,000-token** cold requests (`peak_active_requests=2.0`, 0 preemption, 0 OOM, `MemFree` 3.8 / 3.0 GiB, aggregate `1,919 tok/s`); 980k exact retrieval passed in **`494.58 s`** (`1,980.5 tok/s`, **13.1 s faster** than non-CP §5).
- **Quality & throughput:** 100-item public generation corpus exceeded both vLLM and non-CP §5 (**45/50** 64-tok probes, **49/50** 1024-tok answers, 0 exhausted); API 7/7 passed; agent-cohort follow-up cache hit **96.48%** (`0.479 s` median TTFT, `97.2 ms` max p99 ITL); `decode_bench.py` c1/c2/c4/c8 `44.22 / 85.86 / 157.55–161.09 / 161.01 tok/s` (+2.0% at c8); cold 16k–128k prefill −2.3% to −4.8% vs non-CP §5 (well offset by 2× KV capacity and targeted by §9 row-shard prefill).
- Promoted `"context_parallel": true` in `recipes/flare-glm53.json` and allowed historical provenance key `FLARE_REVISION` in `scripts/flare_config.py` (`HISTORICAL_ENV_KEYS`); 152/152 unit tests pass and 10/10 kit files verified byte-identical across Mac, head, and worker (`flare_drift_check.py`).

## 2026-12-01 — PR #20: Per-position speculative acceptance metrics, agent-cohort cache harness & tested Prometheus alerts

- Added `parse_per_position` / `per_position_delta` to `scripts/spec_metrics.py` and `scripts/flare_bench.py`, deterministic `scripts/flare_agent_cohort_bench.py`, and metric-validated `monitoring/flare-alerts.yml` (152/152 tests passing).

## 2026-12-01 — PR #19: Kit modularization, strict `.env` config schema, drift checker, patch manifest, and docs index

- Added `scripts/flare_config.py`, `scripts/flare_drift_check.py`, `patches/MANIFEST.json`, `docs/INDEX.md`, and `tests/test_flare_kit_s7.py`.

## 2026-12-01 — PR #18: CPU lossless KV compression (`ZKV1`) adopted

- Ran a 3-way A/B evaluation of `--lossless-kv-compression` (`off` vs `cpu` ZKV1 vs `gpu` GKV1) on the §5 core `b01b1f09` using the matched `seed=20261201` workload (128k + 4×32k multi-turn cohorts).
- Adopted `FLARE_LOSSLESS_KV_COMPRESSION=cpu` (`ZKV1/v1/64-pivots`): **−31.34%** NVMe footprint (`3.045 GB → 2.091 GB`, `1.456×` smaller; ~291 GiB raw equivalent inside the 200 GiB/rank cap), `0.685 s` cross-restart 128k restore (`82.2×`), 0 GPU VRAM codec overhead (`3,479,296–3,514,880` KV tokens), and 0% decode regression (`45.29 / 91.58 / 157.63 / 157.42 tok/s`), outperforming `gpu` GKV1 on GB10.

## 2026-12-01 — PR #17: FlashInfer `e34540cc7` + `hyperflare-recipes` `339ca580` non-CP core re-export

- Added split `hyperflare-recipes` + `flare` + `flashinfer` support and `prepare_env: {"B12X_W4A16_A4_PREFILL": "1"}` (working around upstream `serve_peer` omitting `recipe.b12x_environment` on rank 1).
- Re-exported and promoted signed TP2 non-CP core `b01b1f09` (`gb10-tp2-202612020015`, embedding `CodecLayout`, CUDA Graph `USE_NODE_PRIORITY`, RoCE X925 pinning, and SM121 FlashInfer fixes): 20/20 cold prefill wins (+1.2% to +4.9% vs §1; +2.3% to +4.5% vs §2A), 980k exact recall in `507.66 s` (−13.8 s), exact 100-item public generation parity against vLLM (`42/50` 64-tok probes, `46/50` 1024-tok answers), 1.14 GiB lighter rank-0 load, 282 fewer kernels, KV pool `3.52–3.55M`, API 7/7, graceful exit-0 on both ranks.

## 2026-12-01 — PR #16: Multi-host disk-only NVMe prefix retention (Phase 2A)

- Enabled `--prefix-cache-disk /home/nvidia/b12x-flare/prefix-cache --prefix-cache-disk-limit 200G --prefix-cache-memory 0 --prefix-cache-max-age 168h` on both ranks (0.4 GiB intake, `3.55–3.64M` GPU KV tokens, `>= 2×` disk headroom preflight guard).
- Cross-restart NVMe restores: 128k `57.68 s → 0.147 s` (392×), 4×32k cohorts `56.22 s → 2.05 s` (27.5×), 980k after live worker-kill watchdog recovery `521.4 s → 1.625 s` (321×, 99.9998% cached, exact recall).

## 2026-12-01 — PR #15: Production kit reliability & observability hardening

- Replaced `/home/nvidia/b12x/.env` dependency with recipe-driven `flare_production.py wait-memory`, added dual-rank `Allocate cache` / `Join host prefix stores` / `flare_host_cache_*` readiness parsing, copytruncate log rotation (>100 MiB × 5), passive batch-1 decode-TPS degradation monitoring, and `flare doctor` CX7 preflight.

## 2026-12-01 — PR #14: Controlled Flare runtime binary refresh (`571a4471`)

- Refreshed serving binary from `5a4e8679` (`b2eb310b`, arm `127424e9`) to pure upstream Flare `571a4471` (arm `39eaeabd`, policy `balanced`): KV pool jumped `2.34M → 3.71M` (+58.7% via `#646`), constrained `host_stop` decode jumped `+2.28–2.59×` (`#619`), `strict_json` kept MTP speculation (`#626`), and `decode_bench.py` c4/c8 jumped `+68.3% / +56.3%`.

## 2026-11-17 to 2026-11-20 — PRs #5–#13: Reliability, AC-cycle TPS evidence, 1M retrieval & tailnet docs

- **PR #5 (`evidence/tps-ac-cycle`):** Documented post-uptime GB10 decode TPS decay and AC-cycle recovery (`docs/65-tps-regression-ac-cycle.md`, `43.04 / 83.73 / 101.10 / 99.05 tok/s`).
- **PR #6 (`docs/readme-promo`):** Updated top-level README positioning and deployment summary.
- **PR #7 (`improve/startup-reliability`):** Hardened Flare startup page-cache release and pre-sizing memory telemetry.
- **PR #8 (`fix/proxy-survives-failed-start`):** Kept the Tailscale reverse proxy alive across failed startup attempts.
- **PR #9–#10 (`docs/record-deploy-and-capacity-finding`, `docs/correct-capacity-finding`):** Recorded deployment capacity behavior and fractional-reserve blockers.
- **PR #11–#12 (`test/one-million-context-retrieval`, `docs/record-1m-qualification`):** Qualified 1M-context retrieval at `979,581` tokens (4/4 exact with 200 decoys, `docs/66-context-retrieval-1m.md`).
- **PR #13 (`docs/tailscale-client-access`):** Added Tailscale client access and troubleshooting guide (`docs/67-tailscale-client-access.md`).

## 2026-11-17 — PR #4: bounded recovery of a failed Flare startup

- A start that observes a cache pool below the approved gate now records the attempt and exits **75**, which `Restart=on-failure` retries after 60 s. Two retries per six hours are persisted in `local/production-startup-retry/state.json`; the next failure and every non-capacity failure exit **78**, made terminal by `RestartPreventExitStatus=78`, so a restart can only be authorised by that budget.
- `RestartForceExitStatus=` is unusable here: systemd rejects it for `Type=oneshot` before v256 and this host runs 255.4, so the exit code carries the intent rather than a unit directive. Validated on the cluster — exit 75 retried (`NRestarts=5`), exit 78 stayed failed (`NRestarts=0`) — and the unit passes `systemd-analyze verify`.
- 108 local tests pass, including five covering the exit-code contract. The watchdog policy is unchanged: it still never starts a failed owner.

## 2026-11-16 — PR #3: Flare usage and performance documentation

- Updated the README for the installed Flare engine, working SSH client URL, exact serving settings and operational checkpoint.
- Recomputed the selected artifact's published scheduler medians from retained receipts; separated historical B12X/balanced-Flare results and preserved the failed overall gate.
- Reworked “Why this kit” and the same-checkpoint comparison using Exa-reviewed primary sources, including the 1M vLLM playbook and current SparkGLM results. Removed unsupported ranking and exclusivity claims.
- Documentation only; no cluster configuration, restart or benchmark. Research remains paused.

## 2026-11-16 — PR #2: approved Flare release and research checkpoint

- Selected the exact native Flare artifact `127424e9…` / binary `b2eb310b…`
  with core `df214696…`, TP2, four slots, MTP-3, chunk 4096, latency policy,
  reserve 4 GiB and tracing off. The user approved provisional production after
  seven API checks and paused further research.
- Added pinned production startup, bounded persistent watchdog recovery, the
  existing tailnet endpoint and a reboot-persistent adoption rollback. Retained
  the original B12X image and runtime for recovery.
- Fixed initial worker-dispatch readiness and bounded the activation script's
  proxy-listener wait. The first controlled watchdog test exposed retained
  worker failure state; the owner now starts a fresh worker before the head.
  Failed attempts and original-image rollback receipts remain retained. All 100
  local tests pass.
- Retained complete native diagnosis and full MTP 5/5 per-rank replay evidence.
  Preserved the interrupted 100-baseline/86-candidate generation comparison;
  it is incomplete. Warmup and fractional-reserve experiments remain unrun.
- Updated current operations, attribution, historical-document scope and the
  resume checkpoint. Remaining performance, capacity, independent correctness
  and context/state gates are recorded in docs/63 and the ignored spec/TODO.md.

- Verified controlled watchdog recovery and automatic startup after rebooting
  both nodes; post-boot API7/7, exact identities, proxy generation and persisted
  watchdog history pass. Current pool2,347,264 tokens. Host versions unchanged.
- Archived the adoption pending marker and disabled its temporary fallback at
  12:15:45 UTC. Flare startup/watchdog/proxy remain active and enabled.

Detailed startup, watchdog and reboot results are recorded in
[the production checkpoint](docs/63-production-pause-checkpoint.md).
