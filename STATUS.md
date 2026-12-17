2026-12-17 UTC — Built Flare v0.7.5-2 + cap 512 (arm 1b719af9) and exported the stack-075 text (24b39822) and vision (cdcf8001) cores on both Sparks. Then switched production to vision (V) and, by owner decision, kept it although the live gate did not pass (4K image text pause 3.6 s > 3 s). Pool 6.58–6.60M, API 7/7. `.env` comment block `owner-keep` appended on both ranks (backup `.env.bak-vision-075-keep`). [Receipt](receipts/flare-vision-075-20261217/README.md). Rollback C (arm f754cd21, core 61367345) via the deploy kit's `switch.sh revert`.

2026-12-16 UTC — Housekept the kit repository: removed the legacy vLLM-B12X launch files, the November qualification harnesses and finished window receipts (archived at tag `archive/pre-housekeeping-20261216`). No Spark runtime change.

2026-12-15 UTC — Enabled the locked vision dependencies in the kit test workflow. CI checks the Pillow import before the offline suite. Removed an ignored setup-uv input and retained the pinned action's bundled checksums.

2026-12-15 UTC — Staged the v0.7.3 diagnostic binary on both Sparks. [Two fresh incumbent controls missed the capacity floor](https://github.com/Reederey87/glm53-flash-fp4-b12x-2x-dgx-spark/blob/archive/pre-housekeeping-20261216/receipts/flare-073-capacity-20261215/README.md) before any benchmark. Restored f754cd21, both original stores and pins, API 7/7, drift 10/10, pool 6,783,488. No candidate traffic.

2026-12-14 UTC — Built two native binary variants on the idle head and verified both on each Spark. [Rejected stock v0.7.4](receipts/flare-074-abba-20261214/README.md) after four matched launches. Restored f754cd21, both stores, pins, watchdog and proxy. Capped variant stayed offline.

2026-12-14 UTC — Tested scheduler pricing variants in disposable ARM64 containers on the Mac. Removed the test containers and stopped the temporary VM. No Spark installation or runtime change from the CPU tests.

2026-12-13 UTC — Restarted only the idle worker user WirePlumber unit before [qualifying the no-sudo startup](https://github.com/Reederey87/glm53-flash-fp4-b12x-2x-dgx-spark/blob/archive/pre-housekeeping-20261216/receipts/flare-idle-worker-20261213/README.md) on both Sparks. Runtime files match fb71e26, pool 6,990,336, API 7/7, drift 10/10. Native text binary and core unchanged.

2026-12-13 UTC — Pinned Pillow 13.0.0 in the candidate preparation stack and raised the optional image-test dependency floor to 13.0.0. Both Sparks passed 18/18 focused tests using isolated wheel-only environments in `local/vision-074-20261213/pillow-1da3796/kit/.venv`. Existing Flare environments remain unchanged.

2026-12-13 UTC — Isolated the v0.7.4 export sources and froze the candidate lock in the kit. Both Sparks selected the same 97 packages during metadata-only dry runs. No installation or service change.

2026-12-13 UTC — Added the isolated Flare image smoke and a locked optional Pillow group in the kit. The production environment and serving dependencies are unchanged.

2026-12-13 UTC — Both Sparks passed the isolated image export kit checks and text receipt verification. Restored the prior startup files after the [capacity gate](https://github.com/Reederey87/glm53-flash-fp4-b12x-2x-dgx-spark/blob/archive/pre-housekeeping-20261216/receipts/flare-unprivileged-start-20261213/README.md) missed. No binary or core switch.

2026-12-13 UTC — Added opt-in image export to the Flare kit and a candidate recipes patch for `d14ddc9c`. Both shipped recipes remain text-only. No runtime change in this PR.

2026-12-02 UTC: Finalized production provenance, watchdog, and reboot persistence on both Sparks and housekept the `b12x` repository (PR #26). Updated `local/production-decision.json` and `local/production-pin.json` on both nodes (backed up `.bak-20261116`), synced `systemd/` units to `/home/nvidia/b12x-flare/systemd/`, verified `Linger=yes` on both nodes, confirmed `b12x-flare-production.service`, `b12x-flare-production-watchdog.timer`, and `b12x-flare-tailscale.service` are `enabled` and `active` (legacy `vllm-b12x.*` disabled/inactive), `flare_production.py verify` passes on ranks 0 and 1, `flare_watchdog.py` returns `healthy`, and both `127.0.0.1:8001/health` and `100.125.23.98:8000/health` return `ok`. Housekept `b12x`: pruned `receipts/` down to only the 19 current production receipt files (indexed in `receipts/README.md`), moved the 9 parser unit-test fixtures to `tests/fixtures/`, preserved all `docs/`, updated `env.example`, `docs/02-runbook.md`, and `recipes/flare-production-decision-20261202.json`, removed stale `.review-mtp3.txt`, and rewrote `README.md` with the latest receipt-backed benchmarks, benefits, and copy-pasteable deployment guide (`155/155` unit tests pass, `10/10` drift parity).

2026-12-02 UTC: Adopted TODO §10 decode-aware prefill chunk cap (`patches/flare-mixed-prefill-cap.patch`, `--scheduler-mixed-prefill-max-tokens`, immutable arm `f754cd21`, binary `9589d250`, `FLARE_SCHEDULER_MIXED_PREFILL_MAX_TOKENS=512`) on top of `571a4471` + §9 core `61367345` (PR #25). Activates only when `has_active_decoders()` is true (capping prefill/refresh catalog shapes and suppressing two-frame nonterminal prefill stacking), leaving pure prefill and pure decode completely untouched. 407/407 Helios scheduler + 213/213 `flare-cli` Rust tests pass. Matched 3-way A/B (`flare_mixed_bench.py --policy balanced --reps 3`): `decode_overlap` p99 ITL dropped **−59.0% / −59.1%** (`1,430.1 / 1,430.2 ms → 586.9 / 584.7 ms`, clearing the `≥ 50%` gate), max ITL dropped **−73.2%** (`2,576 ms → 689 ms`), `decode1` elapsed dropped **−16.5%** (`34.58 s → 28.86 s`), `unequal_burst` `4k` dropped `3.23 s → 1.73 s` (`128k` unchanged `72.25 s`), pure decode `c1–c8` non-regressing (`44.32 / 86.33 / 162.08 / 160.16 tok/s`), pure cold prefill `8k–128k` non-regressing (`2,425–2,528 tok/s`), KV pool `6,879,232`, API 7/7 passed, watchdog & tailscale proxy active (`cap=1024` Pareto midpoint also measured: `−46.9%` p99 ITL `759 ms`, `−68.5%` max ITL `802–823 ms`, `0/0/0` >1s pauses on `decode1`, faster concurrent `4k` TTFT `7.90 s` vs `13.65 s` — operator-tunable via append-only `.env`). Receipts in `receipts/flare-s10-mixed-20261202/`; pure upstream rollback arm `39eaeabd` preserved on both nodes.

2026-12-02 UTC: Adopted TODO §9 `--row-shard-prefill --row-shard-attention` TP2 CP export core `61367345` (`gb10-tp2-202612020406`, primary SHA `4efbb28c`, `page_tokens=512`, ZeRO-3 RoCE weight gather, distributed `sequence.kda_prefill.segment`, DCP row-sharded sparse MLA, MoE `reserve_sms=4`, device `84.79 / 84.65 GiB` — `0.67 GiB/rank` lighter than §6 CP) on both Sparks (PR #24). Physical GPU KV pool hit **7,180,800** (Boot 1, 278 shared snapshot slots) and **6,902,784** (Boot 2, 267 slots; **+302K–453K** vs §6 CP, **+102.2% / 2.02×** vs non-CP §5, **3.07×** vs original 2.34M; `MemFree` 4.9–5.2 / 3.9–4.0 GiB; graceful `native_returncode: 0` on both ranks). Cold prefill `8k–128k` × `c1/c2/c4/c8` won **18/20 points vs §6 CP** (`+5.4%` to `+7.9%` at `c4/c8` & `c2 32k–128k`, `+25.7%` at `c1 8k`) and **15/20 points vs non-CP §5** (beating non-CP at `128k` across all four concurrencies: `c1 2,352.3` `+0.9%`, `c2 2,434.6` `+5.4%`, `c4 2,416.7` `+3.8%`, `c8 2,419.7` `+4.1%`). Cold 980k exact retrieval (`979,545` tokens, 200 decoys, depth 0.50) passed in **466.443 s** (`2,100.0 tok/s`, **−28.1 s / +6.0% faster** than §6 CP, **−41.2 s / +8.8% faster** than non-CP §5, **−55.0 s** vs §2A). 100-item public generation corpus passed **44/50** (64-tok probes) and **49/50** (1024-tok answers, 0 exhausted); `decode_bench.py` c1/c2/c4/c8 `42.88 / 85.39 / 161.17 (+2.3% vs §6) / 159.93 tok/s`; `agent-cohort` **99.05%** follow-up cache hit (`0.210 s` median TTFT, `92.1 ms` max p99 ITL); API 7/7 passed. Also fixed `incumbent_serving_state(..., include_flare_owner=...)` in `flare_candidate.py`/`flare_run.py` so `serve` does not self-block on `b12x-flare-production.service`. Receipts in `receipts/flare-s9-rowshard-20261202/`; rollback `.bak-pre-s9-20261202` (§6 CP core `06963cac`) preserved on both nodes.

2026-12-02 UTC: Rebased legacy qualification & preflight controllers onto the `b12x-flare-production.service` production owner (TODO §11, PR #23): `flare_candidate.py` now checks `b12x-flare-production.service`, `b12x-flare@<rank>.service`, and legacy `vllm-b12x.service`; `flare_lifecycle.py` accepts `b12x-flare-production-watchdog.timer` and permits `b12x-flare-production.service`; `flare_scale_audit.py` blocks `b12x-flare-production.service` and defaults to the active recipe's `flare_revision`; `flare_qualify.sh` guards against active Flare production units. 155/155 unit tests pass.

2026-12-02 UTC: Completed TODO §8 Step-1 offline feasibility & memory gate for `AngelSlim/GLM-5.3-Flash-DFly2-B6` (`docs/68-dfly2-b6-offline-gate.md`, PR #22). Confirmed Apache-2.0 ungated `19.263 GiB` BF16 checkpoint (`18.00 GiB` / `93.4%` unquantized routed MoE experts) vs `2.003 GiB/rank` reclaimed from MTP layer 45 + `+9.09%` (`12/11`) KV layer reclamation: both raw BF16 (`−28.8%` net KV) and online MXFP8 (`−5.6%` net KV) fail the GB10 KV-neutrality gate, while NVFP4/MXFP4 expert quantization (`~3.0 GiB/rank`) would pass (`+4.3%` net KV, `~7.02M` tokens). Parked pending an NVFP4/MXFP4 safetensors checkpoint and upstream `hyperflare-recipes` `glm53` DFly2 NoPE-MLA/DCP support.

2026-12-02 UTC: Adopted TODO §6 `--context-parallel` TP2 export core `06963cac` (`gb10-tp2-202612020214`, primary SHA `32eb9d71`, `page_tokens=512`, `context_parallel=true`, device `85.46 / 85.32 GiB`) on both Sparks (PR #21). Physical GPU KV pool nearly doubled to **6,728,192 / 6,879,232 / 6,775,808 tokens** across 3/3 cold starts (+89.5% to +93.7% vs non-CP §5, +187% to +194% vs original 2.34M; `MemFree` 5.4–6.1 GiB head / 4.2–4.8 GiB worker; graceful `native_returncode: 0` on both ranks). Passed two concurrent **1,000,000-token** cold requests simultaneously (`capacity-stress-2x1m-s6-cp.jsonl`, `peak_active_requests=2.0`, 0 preemption, 0 OOM, `MemFree` 3.8 / 3.0 GiB; closes §11 2×1M gate), 980k exact retrieval in **494.58 s** (−13.1 s faster than non-CP §5), 100-item public generation corpus exceeding vLLM/§5 (**45/50** 64-tok probes and **49/50** 1024-tok answers with 0 exhausted; closes §11 generation gate), API 7/7, agent-cohort **96.48%** follow-up cache hit (`0.479 s` median TTFT, `97.2 ms` max p99 ITL), and `decode_bench.py` c1/c2/c4/c8 `44.22 / 85.86 / 157.55–161.09 / 161.01 tok/s` (+2.0% at c8; cold prefill 16k–128k −2.3% to −4.8% vs non-CP §5, targeted next by §9). Receipts in `receipts/flare-s6-cp-20261201/`; rollback `.bak-pre-s6-20261201` (non-CP core `b01b1f09`) preserved on both nodes.

2026-12-01 UTC: Adopted TODO §2B CPU lossless KV compression (`FLARE_LOSSLESS_KV_COMPRESSION=cpu`, `--lossless-kv-compression cpu`, `ZKV1/v1/64-pivots`) on both Sparks after head-to-head 3-way A/B (`off` vs `cpu` ZKV1 vs `gpu` GKV1) on the §5 core `b01b1f09`. `cpu` reduced populate disk footprint by **−31.34%** (`3.045 GB → 2.091 GB`, `1.456×` smaller across 25 records; effective 200 GiB NVMe capacity ~291 GiB raw equivalent), restored 128k across restart in `0.685 s` (**82.2×**, 100.0% cached) and 4×32k agent cohorts in `2.859 s` (**19.0×**, 98.46% cached) with 0 errors, kept 0 GPU VRAM codec overhead (`3,479,296` KV tokens, `MemFree` 4.4 / 2.2 GiB), and showed 0% decode regression (`45.29 / 91.58 / 157.63 / 157.42 tok/s`), strictly outperforming `gpu` GKV1 on GB10 (−30.91% disk, `1.028 s` 128k restore, `3,451,392` KV tokens). Receipts in `receipts/flare-s2b-compression-20261201/`.

2026-12-01 UTC: Adopted TODO §5 re-exported non-CP core `b01b1f09` (`gb10-tp2-202612020015`, primary SHA `3c375de7`, `flashinfer@e34540cc7` + `hyperflare-recipes@339ca580` + `flare@571a4471`, `CodecLayout` + CUDA Graph `USE_NODE_PRIORITY` + RoCE X925 pinning). Verified 20/20 cold prefill wins across `8k–128k` × `c1/c2/c4/c8` (+1.2% to +4.9% vs §1, +2.3% to +4.5% vs §2A; 128k c1 `2,330.6 tok/s`; 980k cold `507.66 s` vs `521.42 s`, exact 1/1 recall with 200 decoys), matched `decode_bench.py` c1 `44.81` (+2.5%) / c2 `91.49` (+6.1%), constrained `host_stop_hit` `52.06 tok/s` (+13.5%), 100-item public generation corpus exact parity against vLLM reference (`42/50` 64-tok probes, `46/50` 1024-tok answers, 10/10 JSON/tool/long up to 213k), 1.14 GiB lighter rank-0 load (`86.33 GiB`), 282 fewer kernels (`1,726`), KV pool `3,550,720`, API 7/7, graceful exit-0 on both ranks, and upstream multi-host `serve_peer` `B12X_W4A16_A4_PREFILL=1` fix recorded in `flare_candidate.py`. Receipts in `receipts/flare-s5-e34540cc7-20261201/`.

2026-12-01 UTC: Adopted TODO §2 Phase 2A multi-host disk-only prefix retention (`--prefix-cache-disk /home/nvidia/b12x-flare/prefix-cache --prefix-cache-disk-limit 200G --prefix-cache-memory 0 --prefix-cache-max-age 168h`) on both Sparks (0.4 GiB intake, 3.55–3.64M GPU KV tokens, 3.8–4.7 GiB `MemFree`). Cross-restart NVMe restores: 128k **57.68 s → 0.147 s (392×, 100% cached)**; 4×32k agent cohorts **56.22 s → 2.05 s (27.5×, 98.5% cached)**; 980k retrieval **521.4 s → 1.625 s (321×, 99.9998% cached, exact recall)** after a live worker-kill watchdog recovery (`22 of 22 records on every rank`). Cold decode/prefill within 1.3% of §1 baseline. Phase 2B (`--lossless-kv-compression cpu`) requires a `CodecLayout` in the exported core (absent on legacy `5a4e8679` core `df214696`) and is deferred to immediately after §5 re-export. Receipts in `receipts/flare-s2-prefix-cache-20261201/`.

2026-12-01 UTC: Completed TODO §3 production kit reliability & observability hardening (zero serving-path change): severed `/home/nvidia/b12x/.env` rollback dependency via recipe-driven `flare_production.py wait-memory`, captured both ranks' `Allocate cache ... limited by` + `Join host prefix stores` + `flare_host_cache_*` metrics in readiness receipts, added copytruncate log rotation (>100 MiB × 5) and passive batch-1 decode-TPS degradation detection (`docs/65`) in `flare_watchdog.py`, integrated `flare doctor` CX7 preflight into `flare_production.sh`, and eliminated hardcoded constants and `flare_smoke.py` duplicate/unbudgeted `identity()` calls. 139/139 tests pass; staged and verified live on both nodes.

2026-12-01 UTC: Adopted TODO §1 pure upstream Flare binary refresh (`571a4471`, arm `39eaeabd`, binary `ec6fc3c2`, policy `balanced`) on `/home/nvidia/b12x-flare` serving existing signed core `df214696` (no re-export). 3/3 cold starts passed at 3,705,600–3,713,536 KV tokens (+58.7% via `#646` page-cache release), API 7/7, `host_stop` +2.28–2.59× (`#619`), `strict_json` speculative reasoning at accept length 4.0 (`#626`), matched `decode_bench.py` c1/c2/c4/c8 43.87/86.93/169.79/169.67 tok/s (+1.7/+3.6/+68.3/+56.3%), full cold speed smoke 8k–128k × c1–c8 passing, graceful exit-0 on both ranks, watchdog active. Receipts in `receipts/flare-s1-571a4471-20261201/`.

2026-11-17 UTC: PR #3 updates README.md and docs/06-alternatives.md for selected Flare usage, retained performance evidence and an Exa-reviewed same-checkpoint survey. Documentation only; production settings and the research pause are unchanged.

2026-11-16 UTC: Adopted the explicitly approved provisional Flare release at `/home/nvidia/b12x-flare`; owner/watchdog/proxy enabled, B12X retained as disabled rollback. Controlled recovery and two-node reboot passed; post-boot API7/7, generation and 2,347,264-token pool verified; fallback closed12:15:45.
Research paused; current operations, failed-attempt evidence and resume checkpoint are in docs/63, open tasks in spec/TODO.md and release history in CHANGELOG.md (PR #2).

2026-11-16 UTC: Full-MTP independent original-image recovery/fresh5/5 closed11:10:46; API/watchdog/tailnet active. Paired50-prompt B12X/Flare generation window started with bounded clients and150-minute rollback (docs/53,62).

2026-11-16 UTC: Full checkpoint MTP draft/absorption replay passed5/5 cases on both Sparks, original assertions unchanged;53 healthy memory observations. Recovery/fresh-smoke underway (docs/62). Warmup-only mechanism window frozen/staged, unrun (docs/61).

2026-11-16 UTC: Completed native diagnostic restored original B12X on both nodes; independent5/5/API/watchdog/tailnet verified and fallback closed10:58:35. Guarded full-MTP replay retry now running after both-node CPU tracing/serialization passes (docs/58,60).

## 2026-11-16 UTC — Complete scheduling diagnosis retained

- Docs/55 passes all four trace-integrity arms:178 histories/5,394 completions, zero drops, eight clean native exits and411 healthy memory samples. Independent B12X restoration is underway.
- Docs/60 separates cold discovery, prefill/refresh interference and visible-only output gaps. No performance pass or gate waiver; warmup remains a local unrun proposal.

## 2026-11-16 UTC — Cold-discovery mechanism observed; warmup proposal prepared

- First docs/55 arm validates76 histories/1,129 loss-free completions and clean exits. A completed4k prompt waits7.3312seconds through nine discovery operations before its terminal snapshot; paired diagnosis remains in progress.
- Docs/59 prepares a fixed14-request shape warmup client with strict counters/cold-prefix checks. It is local only, unrun and absent from startup; no performance gate is waived.

## 2026-11-16 UTC — Paired generation controller prepared

- Docs/53 now freezes the original-image B12X and pinned Flare100-request semantic comparison, exact source manifests, bounded clients and independent rollback. Existing fixtures/verdicts unchanged; requires successful MTP recovery; not executed.

## 2026-11-16 UTC — Serialization repair verified; native diagnosis running

- Production-AOT MTP fixture failed before numerical replay because compiler workers reject local closures. Both failures retained; original B12X recovery/fresh5/5 independently closed10:12:07 UTC.
- Docs/58 replaces fixture-only closures with importable callable owners; fresh-process CPU serialization/alias/cycle checks pass on both Sparks without CUDA initialization. Numerical body unchanged; guarded retry prepared, unrun.
- Frozen docs/55 native scheduling diagnosis is running after verified recovery, with continuous memory enforcement and90-minute fallback. No performance or adoption pass claimed.

## 2026-11-16 UTC — Production-capture MTP retry running

- Failed FX-compile window independently restored original B12X images and fresh5/5 at10:04:42 UTC; both test wrappers stopped and fallback closed.
- Frozen AOT MTP retry now runs the unchanged five-case numerical assertions through the serving capture pipeline, with separate memory/fallback protection.

## 2026-11-16 UTC — MTP fixture aligned with production capture

- Interface binding succeeds; both first cases then fail before replay in the legacy FX tracer at raw Triton residual RMSNorm. No numerical result; failed receipts retained and B12X restoration underway.
- Docs/57 replaces only the fixture compiler/capture boundary with pinned production AOT capture, preserving all mathematical operations and exact replay assertions. Guarded five-case retry prepared, unrun.

## 2026-11-16 UTC — Fabric preflight passed; MTP retry running

- CPU Gloo rank exchange/all-reduce passes over192.168.177.10/.11 on both hosts. Failed-window B12X recovery/fresh5/5 closed09:56:31 UTC and fallback disarmed.
- Frozen interface-only MTP retry now runs both ranks under the unchanged five-case numerical gate and memory protection.

## 2026-11-16 UTC — MTP transport fixture correction

- Complete MTP replay failed before numerical work because Gloo chose hostname loopback. Original failure retained; B12X restoration underway.
- Docs/56 reuses the already-qualified Flare route/interface helper, preserving every numerical statement and bound. CPU fabric preflight and guarded full retry are prepared, unrun.

## 2026-11-16 UTC — Feedback recovery closed; complete MTP replay running

- Passing feedback gate independently restored B12X with fresh5/5 at09:49:50 UTC and disarmed its fallback.
- Frozen five-case complete MTP draft/absorption replay now runs on both Sparks behind separate memory/fallback protection; no numerical bound or production ownership change.

## 2026-11-16 UTC — MTP feedback reference passed

- Both ranks pass4/4 fresh-process capacities and100 replay observations with original norm/GEMV bounds, unchanged runtime hashes and35 healthy memory samples. Gate09:43:23 UTC; independent B12X recovery underway.
- Docs/55 prepares loss-free native diagnosis of the complete retained mixed/long-output workloads; existing binary and benchmark bodies remain unchanged. Three local validator tests pass; trace window unrun.

## 2026-11-16 UTC — ABBA rollback verified; MTP feedback running

- Independent B12X original-image/API/watchdog/tailnet recovery and fresh5/5 smoke verified09:40:08 UTC; fallback closed. The10 unresolved ABBA points remain open.
- Frozen four-capacity MTP feedback fixture now runs on both nodes with its own memory guard and90-minute fallback. No production ownership or serving arithmetic change.

## 2026-11-16 UTC — ABBA completed; performance remains unqualified

- All348 measured requests, four7/7 smokes and both-rank clean exits passed;754 healthy memory observations. Registered80-point comparison retains10 unresolved adverse medians and zero separated regressions; no adoption or full-speed/capacity bypass.
- Automatic B12X restoration is underway. Raw receipts and exact distributions are retained in performance-abba-*; independent MTP gates remain prepared and unrun.

## 2026-11-16 UTC — Vocabulary gate closed; ABBA performance running

- Independent B12X recovery/fresh5/5 closed08:26:27 UTC and numerical fallback disarmed. Both actual checkpoint vocabulary cases pass on both ranks with unchanged bounds.
- Frozen four-start performance-abba-window-20261116T220000Z began after closure, with continuous notifying memory guard and120-minute rollback. No production ownership change or performance verdict yet.

## 2026-11-16 UTC — Checkpoint vocabulary reference passed

- Direct/indexed1/4/16-row native replay passes both ranks with raw-checkpoint FP64/Gloo reference, unchanged bounds and maximum absolute logit difference0.00390625. Initial fixture failure and verified08:19:06 UTC rollback retained. Passing-window independent B12X recovery underway.
- Prepared fixed ABBA repetition of complete mixed and long-output suites (docs/50), with80 timing/acceptance points and continuous memory enforcement. No serving-code or boot-ownership change.

## 2026-11-16 UTC — Vocabulary test descriptor corrected

- Initial checkpoint-head test stopped before numerical comparison because16 physical rows were described as16 requests against four executor slots. Both failed exits retained; automatic B12X restoration underway. Docs/49 retry uses batch4/width4 for that component graph, retaining all operands, bounds and original assertions.

## 2026-11-16 UTC — Complete target replay passed; vocabulary reference prepared

- Both capacities65/4096 passed on both ranks in fresh processes with127 healthy memory samples and unchanged runtime hashes (docs/48). Independent B12X recovery/fresh5/5 closed08:07:54 UTC; fallback disarmed.
- Docs/49 prepares actual checkpoint MXFP8/A16 vocabulary reference against raw-byte FP64 dots and independent Gloo gather, retaining upstream bounds and replay assertions. No serving artifact or production ownership change.

## 2026-11-16 UTC — Isolated full-target retry started

- Aborted target window independently restored B12X/fresh5/5 at07:49:53 UTC and disarmed fallback. target-isolated-window-20261116T190000Z now runs the unchanged45-layer fixture with fresh per-capacity processes, per-case memory gates, notify/watchdog protection and90-minute fallback; no target result yet.

## 2026-11-16 UTC — Full-target lifecycle adaptation corrected

- Aborted first-case autotuning at07:43:07 UTC after finding that upstream uses fresh GPU processes per capacity; no target pass/failure claimed. Docs/48 preserves that isolation with separate uv/pytest children, per-case memory gates/XML/exits and the unchanged numerical fixture. B12X restoration is underway.

## 2026-11-16 UTC — Layer qualification closed; full target replay started

- Independent B12X recovery/fresh5/5 verified07:38:16 UTC; layer fallback disarmed. The frozen complete45-layer target fixture is now loading on both ranks behind verified notify/watchdog/memory protection and its90-minute fallback. No production ownership or serving artifact change.

## 2026-11-16 UTC — Representative complete-layer gate passed

- Corrected-name rerun passes9/9 cases on both ranks in83.46s/83.72s; actual pytest/wrapper exits0,19 healthy memory samples and unchanged runtime hashes. Controller gate receipt07:31:28 UTC is retained in layer-verified-*; independent B12X recovery is underway before complete-target replay.

## 2026-11-16 UTC — Layer wrapper retry and verified recovery

- Initial same-selection window independently restored both original B12X images and passed fresh5/5 smoke at07:29:37 UTC; fallback disarmed. The corrected-name wrapper now runs the identical nine-case fixture behind the tested memory guard; complete-target files are staged but remain gated.

## 2026-11-16 UTC — Same-selection layer arithmetic passes; receipt retry prepared

- Both ranks pass all9 original-bound cases (95.37s/94.74s). The4096-token selector sets are identical but ordered differently; matching order makes every observed intermediate exact.21 memory samples pass. A stale expected test-name prefix makes the wrapper reject these pytest0 results; docs/47 freezes a full unchanged-fixture rerun with the corrected validator.

## 2026-11-16 UTC — Matched-state replay diagnosis

- Docs/45 retained nine observations/rank: eager, Python graph and native graph all vary at attention by max0.001953125; normalized inputs/state repeat and all values are finite. Both original assertions fail;12 memory samples pass. Docs/46 prepares the pinned MLA same-selection reference contract for complete layers; no serving arithmetic or tolerance change.

## 2026-11-16 UTC — Deployed-mode layer failure retained; stage diagnostic prepared

- Both ranks passed5 cases then failed layer3/prefill4096 exact attention comparison:5,954,429/16,777,216 values differ, maxabs0.001953125. All69 memory samples passed. Original B12X restoration and fresh5/5 smoke verified07:11:54 UTC; fallback disarmed. Docs/45 freezes matched-state eager/graph/native stage diagnostics with unchanged assertions; production remains unqualified.

# Status

## 2026-11-16 UTC — Monitor fault probes pass; protected layer retry running

- CPU-only notify probe passed06:58:19 UTC: first healthy sample established readiness, two healthy observations completed, invalid startup exited2 and triggered its receipt fallback, heartbeat stall produced Result=watchdog and triggered its separate fallback. Probe units/timers cleaned up.
- Aborted-window B12X recovery independently passed5/5 smoke, original images and API/watchdog/tailnet; fallback disarmed. The unchanged A16 fixture is running under docs/44 with alphabetic labels, verified monitor hashes on both nodes, Type=notify/WatchdogSec30/OnFailure and a90-minute fallback.

## 2026-11-16 UTC — Aborted layer retry; memory guard readiness corrected

- The layer-a16 monitor rejected the numeric label before sampling, while Type=exec allowed ranks to start. Aborted immediately on detecting the missing guard; inspected free memory exceeded100GiB on both nodes. No qualified result is claimed. B12X restoration is running.
- Added native systemd readiness/heartbeat notifications and registered CPU-only startup-failure/stall probes.83 local tests pass. New alphabetic layer-native retry retains exact numerical fixture and uses Type=notify,30-second watchdog and OnFailure restoration; docs/44.

## 2026-11-16 UTC — Stress recovery verified; deployed A16 layer gate running

- Independent stress-window B12X recovery passed fresh5/5 smoke, original images on both nodes, API/watchdog/tailnet and absent native PIDs. Closure receipts retained and fallback disarmed. Frozen docs/42 nine-case A16/calibrated-A4 layer gate is now running on both nodes, with source hashes verified and its90-minute fallback armed. Full-target docs/43 remains gated on success and verified recovery.

## 2026-11-16 UTC — Fixed-output comparison completes

- Both policies completed12 cold requests with256 outputs, every finish reason length, both native exits0/no forced kill and70 passing memory samples per arm. Strict local revalidation matched the remote comparison.13/17 points show no adverse median over2%; four require repetition, none is a separated regression. Cohort median119.258→119.561s (+0.254%);32k TTFT41.232→44.244s (+7.31%, overlapping ranges). This is complete stress evidence, not a performance pass. B12X restoration and independent smoke are running.

## 2026-11-16 UTC — Layer fixture expert-mode mismatch isolated

- Initial layer test inherited GlmWeightLoader A4 default; the pinned Spark bootstrap uses A16 owner with calibrated A4 prefill. Dense activation mode does not change that loader default. Prepared docs/42 retry explicitly matching the deployed owner, with additional identity assertions and every numerical bound preserved. The A4 failure remains retained; the A4 repeatability diagnostic is deferred. No serving source/core change.

## 2026-11-16 UTC — Layer-window recovery verified; fixed-output retry running

- Both failed layer-test processes exited1 and no longer run. Independent B12X restoration passed5/5 smoke, both original images, API/watchdog/tailnet and absent native PIDs; closure receipts retained. The fixed-output retry is running under docs/40 with a separate60-minute fallback, supported ignore_eos and per-request failure journaling. Numerical layer failure remains an adoption blocker; docs/41 diagnostic is frozen for the next independent window.

## 2026-11-16 UTC — Complete-layer gate finds output mismatch

- Both ranks passed layer0 decode2/prefill65/prefill4096, then failed layer3 decode2 final output:2192/32768 values outside original rtol0.01/atol0.001, max absolute0.015625. State, rank equality, routing and recorded intermediate checks passed before this assertion. Both pytest exits1; all memory observations passed. Automatic B12X restoration is running. No bound or serving code changed. Matched-state repeatability diagnostic registered in docs/41; failed receipts retained.

## 2026-11-16 UTC — Long-output failure retained; two-host layer gate running

- Balanced rep0 completed four256-output requests; rep1 stopped on a short output, and latency did not run. All45 memory samples passed; both native exits0 without forced kill. B12X restoration independently verified06:17:25 UTC with fresh5/5 smoke, both original images and API/watchdog/tailnet; fallback disarmed. EOS cause cannot be proved because the old client discarded failed-batch observations.
- Exa and pinned API support `ignore_eos` for fixed budgets without altering sampling. Prepared a versioned fixture and flushed per-request diagnostics; all81 local tests pass. Retry registered in docs/40. Two-host layer replay (docs/39) is now running with the exact private extension staged only to worker qualification, source checks passed and90-minute fallback armed.

## 2026-11-16 UTC — Long-output comparison running

- Frozen docs/37 window started after verified MLA closure. Preflight caught an older comparator before B12X stop; staged the reviewed helper (only diagnostic-loader additions; distribution rule unchanged). Balanced7/7 API checks passed; pool2,343,168 remains below floor. First four cold prompts completed256 outputs each; all memory samples pass so far. Separate two-host complete-layer replay adaptation is prepared but unrun (docs/39).

## 2026-11-16 UTC — Corrected MLA observation passes

- All6 TP2 native-activation MLA cases passed in30.59s with zero skips/errors/failures and unchanged exact stage/state/selection/allocation assertions. Existing final outputs had already matched; exposing the actual attended return resolves the diagnostic placeholder defect. Seven memory samples passed and runtime ledgers/core/supervisor stayed unchanged. B12X restoration verified06:04:45 UTC with fresh5/5 smoke, original images and healthy API/watchdog/tailnet; fallback disarmed06:04:46 UTC.

## 2026-11-16 UTC — MLA diagnostic return defect isolated

- Initial six-case MLA gate failed only attended-stage comparisons; expanded/final outputs and other assertions passed. Exact pinned forward computes attention but leaves its diagnostic attended field at zero. Prepared a qualification-only binding of the actual tensor, with full-method AST identity after removing that single binding; all original numerical assertions remain. No serving source/core changed. Failed receipts retained; B12X restoration verified05:57:20 UTC with fresh5/5 smoke, original images and API/watchdog/tailnet; fallback disarmed. Corrected observation retry started under its separate60-minute fallback. See docs/38.

## 2026-11-16 UTC — Native MLA replay window started

- Frozen docs/34 six-case TP2 native-activation MLA wrapper is staged in the private qualification path. Source hashes and60-minute fallback verified before B12X stop; no build, core or serving-wrapper change. This is per-rank replay evidence, not full-model equivalence.

## 2026-11-16 UTC — Bounded native diagnostic completes

- Both25-request captures are loss-free (414/405 native completions), with both native exits0/no forced kill and all memory samples passing. Decoder0 p95 is0.09946/0.10010s; the earlier jump did not recur. Maximum gaps1.310/1.408s include ordinary1536-token plus refresh256/512-token prefills. Short-arrival phase differs with initial3072 versus4096 chunks. See docs/36; performance remains unresolved. B12X independently restored05:48:56 UTC with fresh5/5 smoke, original images, active API/watchdog/tailnet and no native PIDs; fallback disarmed05:48:57 UTC.

## 2026-11-16 UTC — Fractional serving reserve prepared locally

- Exa and pinned memory allocator review support decimal runtime reserves. Local launcher now permits a128MiB trial step while retaining the one-GiB minimum, both-rank symmetry and unchanged preparation. All79 local tests pass. Runtime remains on frozen wrapper41b65a5a/reserve4; capacity tuning and hardware gates remain pending. See docs/35.

## 2026-11-16 UTC — Bounded native diagnostic started

- Registered docs/33 diagnostic is running with unchanged artifact127424e9/binaryb2eb310b, core and wrapper. Both policies trace identically on head; one repetition is diagnostic only. Both runtime snapshots retained and60-minute fallback armed before B12X stop. No production adoption or new engine change.

## 2026-11-16 UTC — Expert arithmetic and replay gate passes

- All 54 pinned SM121 cases passed in166.71s: declared A16/A4 poisoned replay8, calibrated A4 float64 reference21, compressed/native expert replay24, planned live-count A16 replay1. No skips or relaxed bounds; pytest exit0 and XML retained. Supervisor, accepted-core and both runtime ledgers unchanged.
- B12X restoration independently verified05:32:52 UTC: fresh5/5 smoke, both original images, API/watchdog/tailnet and absent native PIDs. Fallback disarmed only after these checks. These are component results. Full-model/state/capacity and mixed performance remain open; next native diagnostic is registered in docs/33 with the same scheduler binary.

## 2026-11-16 UTC — Bounded mixed gate remains unresolved

- Both arms completed 75 requests/9 cases. Of 61 points, 25 have adverse medians with overlapping repetition ranges; none is a separated regression. Small-prompt TTFT improves, but decoder0 p95 gap rises from 0.101s to 0.349s. Full matrix was not started; automatic B12X restoration began 05:16:26 UTC and was verified05:23:10 UTC with fresh5/5 smoke, original images and watchdog/tailnet; fallback then disarmed. See docs/32 and retained paired receipts.
- Native scheduling is unchanged while the delivery-gap distributions and arrival-phase patterns are investigated with Exa. The separately guarded 54-case expert numerical window is frozen for execution only after this window closes with verified B12X restoration.

## 2026-11-16 UTC — Fresh scheduler comparison and remaining gate tooling

- Fresh balanced completed75 requests/9 cases,109 memory samples and both native exits0/no forced kill. Bounded-latency started with7/7 API checks and enforcing memory monitor; measured pool2,331,392 tokens remains below adoption target. The180-minute fallback stays armed; no adoption decision.
- Local production readiness now enforces the measured2,350,210-token floor on boot/recovery. Registered54 pinned expert arithmetic/replay cases and a matched12-request long-output client; neither GPU workload has run. Local suite78 tests passes; see docs/27,30–31.

## 2026-11-16 UTC — Loaded lifecycle correction passes

- Corrected wrapper passed loaded graceful shutdown in9.75s: both actual native exits0, no forced kill, stream closed and operation locks released. Worker exited naturally about1s after head. Injected worker SIGKILL passed in3.32s: head native exit1, no forced kill, visible failure and released locks. Both fresh starts passed7/7 API smoke.
- B12X restoration verified04:53 UTC with original images, fresh5/5 smoke and watchdog/tailnet; fallback disarmed04:53:34 UTC. Exact receipts are `peer-drain-*`; production boot/watchdog remains unenabled. Fresh scheduler comparison registered in docs/29.

## 2026-11-16 UTC — Bounded window stopped on native peer shutdown

- Balanced completed and validated all75 requests/9 mixed cases, but transition failed: head native exit0; worker received SIGTERM and returned-15. The latency arm and full matrix did not run. B12X restoration started automatically04:33:51 UTC; verified04:41 UTC with both original images, fresh5/5 smoke and watchdog/tailnet. Fallback disarmed04:41:20 UTC.
- Exa and pinned upstream launch/Orbit source require up to30s peer drain after the head exits. The wrapper previously stopped the worker immediately. Prepared a bounded natural-drain correction without masking native failures; 75 local tests pass; independent loaded-lifecycle gate in docs/28 is running under a60-minute fallback.

## 2026-11-16 UTC — Bounded scheduler built; untraced mixed gate running

- Original age-policy control reproduced the late-short assertion failure; its other6 tests passed. Bounded native scheduler320, dashboard13, metrics4, config2 and CLI1 checks passed (2 manual benchmarks ignored), then release build passed with unchanged locks. Artifact127424e9 / binaryb2eb310b is verified on both nodes. A mistyped commit suffix in the invocation was corrected in a new immutable manifest after checking frozen Git input hashes; original provenance retained.
- Guarded041500Z window is comparing both policies with the same binary, trace off, fixed core and memory limits. Balanced passed7/7 API checks; performance remains pending. Local production owner/watchdog/pin/rollback files are prepared but not installed or enabled;72 Python tests pass. See docs/26–27.

## 2026-11-16 UTC — Mixed native diagnosis complete; bounded correction prepared

- Both captures are complete and loss-free with matched25 requests/360658 prompt tokens. Latency selected measured3072-token prefill steps taking1.38–1.43s during decode, explaining native/client gaps near1.5s. Balanced used smaller steps. The earlier36s late-short delay did not recur and is not claimed reproduced.
- B12X restoration verified04:13 UTC: both original images, fresh5/5 smoke, API and watchdog/tailnet active, native ranks inactive. Fallback disarmed04:13:37 UTC.
- Prepared bounded prompt promotion with balanced selection while decoders are active, plus native CPU counterexample/regressions. Exa and local source review, exact limits and the next guarded gate are in docs/26. Native candidate tests/build/performance are pending.

## 2026-11-16 UTC — Observer built; matched mixed capture running

- Native dashboard/capture13, metrics4, scheduler-filter316, config2 and CLI1 tests pass (2 manual benchmarks ignored). Both locks unchanged; release artifactde4c3f7c / binary7c27ae5e is verified on both nodes.
- An artifact-selection uv invocation failed before serving; retained it and restored B12X. Closure verified03:47 UTC, fresh smoke5/5; prior fallback disarmed03:47:29 UTC. Actual launcher/provenance preflight passed on both nodes.
- Serving-only window035000Z passed idle-memory gates and balanced is healthy with enforcing memory capture. No native scheduler change or adoption; zero-loss gate stays strict.

## 2026-11-16 UTC — Mixed trace rejected on telemetry loss

- Balanced diagnostic client completed25 requests/3 cases;37 memory samples and both native exits passed. Trace retained fences1..399 but reported one unclassified lost update, so its zero-loss gate failed and latency did not run. B12X restoration verified03:28 UTC: original images, health200, fresh smoke5/5 and watchdog/tailnet active; fallback disarmed03:28:03 UTC.
- Exa/source reconciliation attributes loss to try-lock contention rather than capacity. Prepared5s bounded polling and separate completion-loss counter without relaxing the zero-loss gate; native tests/build and retry registered in docs/25. The first native test build failed on a missed test-call argument (exit101), before candidate startup. Fixed that call; B12X restoration verified03:35 UTC with fresh5/5 smoke, and fallback disarmed03:35:14 UTC. Fresh retry034000Z passed the idle-memory gate and is running native tests; scheduler policy is unchanged.

## 2026-11-16 UTC — Latency candidate rejected; B12X restored

- Untraced mixed gate completed75 requests/9 cases but rejects latency policy:
  decoder maximum delivery-gap median worsens57.55%; a late short arrival waits
  about36s in two reps. Full speed/lifecycle gates were not run after failure.
- Restored both original B12X images, health200, fresh smoke5/5 and active
  watchdog/tailnet. Both native ranks inactive; fallback disarmed03:11:00 UTC.
  Both runtime ledgers append rollback selection. See docs/22 and receipts.

## 2026-11-16 UTC — Latency qualification and production delivery target

- Registered docs/22 and staged corrected lifecycle/client bytes atomically on
  both nodes. Snapshot ledgers/identities retained; B12X was idle before stop.
  Both idle-memory gates passed; unchanged artifact406f7d03/core df214696 started
  with latency policy. Diagnostic probe is running with enforcing memory checks.
- Automatic B12X restoration is armed for05:41:30 UTC. Production adoption,
  boot/reboot checks and merge to main remain the explicit final target, recorded
  in docs/23; no existing qualification requirement is waived.
- Latency native trace passed: matching524288-token work finishes at25/50/75/100%
  instead of99.29/99.46/99.61/100%. TTFT59.86/118.81/178.45/236.87s; diagnostic
  mean improves36.71%.61 memory observations and both actual native exits pass.
  Trace-off restart passed7 API checks; matched mixed workload is running.

## 2026-11-16 UTC — Native interleaving confirmed; stronger exit evidence

- Balanced trace validates all four cold128k histories with zero lost records;
  first completion follows99.29% of cohort prompt work. Diagnostic TTFT233.5–236.0s.
  Additional Exa evidence and limits are recorded in docs/21.
- Fixed supervisor success masking native failure; lifecycle checks now require
  invocation-bound native exit records.61 local tests pass. Loaded hardware
  qualification remains open; earlier service status is not native exit proof.
- Both native ranks stopped after the diagnostic. The existing04:57 UTC fallback
  remains armed for the next registered scheduler arms; no production adoption.
- The untraced balanced restart passed7 API checks; matched mixed workloads are
  running with memory enforcement. Added the strict offline75-request comparator
  after Exa measurement review;65 local tests pass.
- Balanced mixed control completed and validated75/75 requests,9/9 cases and114
  memory samples. Native children both exited0 without forced kill. A verifier
  incorrectly required a local stop signal on the already-drained worker,
  triggering restoration before latency activation. Exa/pinned `serve_peer`
  confirms coordinated exit; the checker now accepts that shape while retaining
  actual exit0/no-kill requirements. B12X restored and verified02:37 UTC: original
  images, health200, fresh smoke5/5, watchdog/tailnet active. Fallback disarmed
  at02:37:27 UTC. Corrected lifecycle checker awaits staging in the next window.

## 2026-11-16 UTC — Bounded native completion capture prepared

- Added a separate observer patch using Flare's existing nonblocking telemetry,
  with explicit CLI activation, bounded output and incomplete-capture detection.
- Launcher coverage passes 52 local tests. Native Rust tests, release build and
  live order capture are registered in docs/20. The worker build is running in
  the authorized window; B12X is stopped and fallback is armed for04:57 UTC.
- Added four passing trace-validation tests. Native dashboard/capture12 and
  scheduler-filter316 tests passed (including four metrics tests); two manual
  planning benchmarks were ignored. Config2 and CLI1 passed; release build passed
  with retained exit0. Immutable artifact406f7d03 is verified on both nodes.
- Serving preflight found that historical invalid ledger values prevented later
  corrections. Validation now applies to final assignments only, without shell
  evaluation;57 local tests pass. Neither rank had started during those failures.

## 2026-11-16 UTC — Full scale audit passed; additional Exa qualification

- All42 routed expert layers and19,025,362,944 scales pass the packed-boundary population
  audit. Retained exit0, independent histogram validation and unchanged hashes
  are recorded in docs/19; native arithmetic remains unqualified.
- Exa review adds operator-preemption tradeoffs and identifies the missing
  headless native trace. The latency release remains inactive; docs/17–18 retain
  this prerequisite before hardware performance claims.
- Targeted checkpoint cache advice restored head MemFree from88 to114GiB;
  B12X restored at01:44 UTC: original images, health200, smoke5/5 and active
  watchdog/tailnet; the fallback timer was disarmed after verification.

## 2026-11-16 UTC — Mixed-workload client and live scheduler gate prepared

- Added exact-token unequal bursts, timed short arrivals and observed active
  decode overlap, retaining delivery times and rejecting incomplete evidence.
- 49 local tests pass. Registered balanced/latency comparison on one immutable
  binary/core plus the full B12X matrix, unchanged memory/performance bounds.

## 2026-11-16 UTC — Native latency release built and staged inactive

- Worker release build passed with retained exit0 and unchanged Cargo locks;
  isolated artifact6626c785 is hash-verified on both nodes. Original CLI retained.
- Build unit stopped with MainPID0. No serving configuration selected the new
  binary; full scale audit continues and live performance remains unqualified.

## 2026-11-16 UTC — Additional Exa evidence for latency qualification

- Compared primary aging, cross-GPU scheduling, Sarathi and current vLLM sources.
  Evidence supports a waiting-time hypothesis but does not predict this GPU/model.
- Documented mixed-arrival/decode-gap checks and limits in docs/17; no change to
  the frozen treatment or its numerical/performance acceptance thresholds.

## 2026-11-16 UTC — Prompt-latency candidate passes native CPU coverage

- Added opt-in age-aware prompt completion ordering; at four equal prompts,
  first outputs move from chunks29/30/31/32 to8/16/24/32 in the native selector.
- Worker tests:317 scheduler,2 config,1 CLI passed;2 manual planning benchmarks
  ignored, not passing evidence. Both Cargo locks unchanged; serving untouched.
- Added immutable native-binary selection and append-only policy rollback;
  45 local tests pass. Release build and live latency qualification remain open.

## 2026-11-16 UTC — Production authorization and scheduler fix priority

- User explicitly authorized adoption after qualification, boot/watchdog ownership
  and controlled reboot verification. Recorded the full requirements in TODO.
- Registered a separate worker CPU prerequisite window to fetch locked test
  dependencies after the offline attempt ended; serving artifacts remain frozen.

## 2026-11-16 UTC — Worker scheduler diagnostic stopped before compilation

- The isolated CPU diagnostic failed offline dependency resolution (`rcgen`
  missing), with retained exit101. No test ran and no dependencies were installed.
- Recorded the failure and unchanged preparation source in docs/15 and receipts;
  stopped its exact worker unit, verified MainPID=0. Head scale audit continues.

## 2026-11-16 UTC — Full scale scan active; scheduler diagnostic frozen

- The head is scanning all 42 routed-expert layers under the registered
  70-minute CPU limit after both idle-memory gates. B12X is intentionally stopped;
  automatic restoration is armed for 02:10:40 UTC.
- Added a CPU-only production-selector diagnostic for the two existing scheduler
  presets. It will run in a separate worker test worktree with cached dependencies
  and resource limits; no serving binary or runtime configuration changes.

## 2026-11-16 UTC — Selected-layer CPU scale audit completed

- On the idle head, independently decoded every expert in layers 3, 24 and 44
  for both TP2 partitions: 1,358,954,496 scales, none below the packed A16
  boundary, no CUDA initialization. Runtime hashes remained unchanged.
- Recorded the scope and evidence limits in docs/14. The remaining 39 target
  layers and native packing/replay are still open; a separate all-layer window
  is pre-registered. B12X was restored at 00:38 UTC with original images,
  health200, smoke5/5 and watchdog/tailnet active; the timer is disarmed.

## 2026-11-16 UTC — Full native matrix completed; latency gate failed

- Collected and validated all 84 matched rows per engine, 315 matching request
  hashes, 225 cold prefills and 90 full 200-token decodes. Aggregate decode
  improves 7.4–13.9%; 14/20 per-request prefill points regress beyond the gate.
  Full measurements and the Exa-guided scheduler investigation are in docs/13.
- Serving memory passed 1,035 observations on both nodes. The loaded lifecycle
  client failed before sending a signal because its property count was wrong;
  fixed exact-field validation locally, with 42 tests passing. Hardware rerun
  remains open. Both Flare ranks subsequently stopped cleanly for B12X restoration.
- B12X restoration verified at 00:22 UTC: original image on both nodes, health
  200, smoke 5/5, watchdog and tailnet active. The restoration timer is disarmed;
  candidate ranks remain stopped and no production adoption occurred.

## 2026-11-15 — Reproduction guide aligned with current acceptance guards

- Documented all seven accepted-core fields, the exact export receipt, verified
  native inspection, public-profile handling and atomic transfer to the peer.
  Exa signing documentation confirms local signature trust is not NVIDIA identity.
- Updated the README to the native-activation core and current evidence. No
  runtime or measurement client changed; the full speed matrix remains active.

## 2026-11-15 — Full-layer scale audit prepared for an idle window

- Added a CPU-only audit of every expert in selected target layers, both TP2
  partitions, independent CSF decoding, and the full-layer A16 lifting factor.
  It records scale counts and source hashes; it is not native replay evidence.
- Forty local tests pass. A separate bounded idle window is registered before
  scanning actual checkpoint values. The live serving matrix is unchanged.

## 2026-11-15 — Precision audit narrowed the remaining A16 check

- Updated the audit with the49 passing component cases and verified native core
  metadata limitations. Source review found a conditional packed-scale discard
  boundary whose applicability to the full GLM layers is still unmeasured.
- Exa and local source evidence distinguish this from a demonstrated checkpoint
  failure. No engine or precision setting changed; the live matrix continues.

## 2026-11-15 — Strict matched-matrix comparison prepared

- Added full-matrix validation of request identity, token counts, cold-cache
  observations, timing and per-run speculative rates. Reports preserve all
  repetitions and distinguish separated regressions from noisy median changes.
- Thirty-six local tests pass, including rejection of incomplete/mismatched
  evidence. No running client or engine changed; final comparison waits for
  the native matrix to finish.

## 2026-11-15 — Loaded lifecycle qualification prepared

- Added a guarded candidate-only client for rank-zero shutdown and injected worker
  loss during observed active decode. Each requires terminal rank states, closed
  HTTP streams and released operation locks; the explicit rollback timer remains
  armed. Exa and the pinned local engines informed the pre-registered checks.
- Thirty-two local tests pass. The live speed matrix remains undisturbed; neither
  lifecycle check has run yet. No engine, checkpoint or serving knobs changed.

## 2026-11-15 — Native-activation core exported and serving smoke passed

- Export f6a8f3e completed with both ranks exit0; new core df214696 has verified
  signatures,59 graphs/rank and exact local activation provenance. Primary hash
  `2c47847a8fa28aa375af499973e5d8f8a7259136b0b3347a1fcf7b4fb711d0c6`.
- Native serving is healthy on both nodes; all7 API checks passed. Cancellation
  followed35 generated tokens, recorded one cancellation, drained all slots,
  and subsequent generation passed. Numeric T0 clamping and string rejection
  are verified; default reasoning remains Max. Receipts:
  `receipts/flare-qualification-20261115/native-activation-{export,smoke}.json`.
- At reserve4, loaded86.59GiB/rank, planned cache14.97GiB,2,295,552 tokens and
  178 shared snapshots. Capacity remains2.33% below B12X; no adoption claim.
  B12X is intentionally stopped during the serving trial, whose fallback is
  armed for2026-11-16 01:10:57UTC. The memory monitor is active; speed, retrieval,
  full-model numerical and lifecycle gates remain open. Cold concurrent
  precheck passed4/4 with zero cached tokens; full matched speed matrix started
  at22:46:06UTC in b12x-flare-native-full-bench-20261115T224057Z.service.

## 2026-11-15 — Continuous serving-memory gate prepared

- Added five-second two-node host-memory receipts and optional enforcement of
  the existing 1.5GiB free / 8GiB available serving limits through the pre-armed
  restoration service. Source-qualified through Exa and the local engines.
- Thirty local tests pass. The monitor is not running during export and changes
  no engine or memory settings. Native graph warmup/compilation passed; export
  publication remains in progress under the existing rollback timer.

## 2026-11-15 — Native export running; matched retrieval tooling prepared

- Frozen runtime f6a8f3e is exporting on both Sparks with native activations
  confirmed in its resolved plan. B12X is intentionally stopped; automatic
  restoration is armed for 2026-11-16 00:04:22 UTC. Both memory gates passed.
- Added a pinned-fixture cold/forked retrieval client with observed cache checks,
  per-run speculative deltas, graph shapes and sanitized receipts. All27 local
  tests pass; no live retrieval claim yet. The running export bytes are unchanged.

## 2026-11-15 — Native dense activations pass all component checks

- Frozen kit 6bf1900 passed all 49 SM121 checks: weights12, indexer4, KDA2,
  state31. Both KDA geometries have output relative L2 0.0, and every original
  prefix-state/history/subsequent-decode bound passed. Resolved blockscaled
  input/output projections use quantized mode; BF16 partitions remain BF16.
- B12X restored at 22:09:00 UTC; smoke5/5 and both original images verified at
  22:10:03, watchdog/tailnet active, restoration timer disarmed. Candidate stopped.
  Receipt: `receipts/flare-qualification-20261115/numerical-native-activation-window.json`.
- Added the supported export option and local provenance checks binding the
  successful resolved plan to a newly published primary hash. The old accepted
  core cannot satisfy the new guard. This supplements the upstream signed
  manifest, which omits this option; it is not a signed precision attestation.
  A separate export/serving trial remains unrun; reserve stays 4 GiB.

## 2026-11-15 — Indexer replay qualified; KDA error begins in projection

- Diagnostic kit e8b6ac0 passed all four SM121 indexer replay cases after using
  production MLA's mixed-projection factory; 12 weight and 31 state checks also
  passed. Both original KDA graph errors reproduced exactly. The first observed
  discrepancy was input projection: relative L2 .02567028 TP2 / .02558133 TP4,
  before convolution/recurrence. Diagnostic output error matched the original
  graph measurement; observations alone do not establish a serving fix.
- Restored B12X at 21:58:08 UTC; smoke5/5 at 21:58:36, unchanged image identities,
  watchdog/tailnet active, safety timer disarmed. Receipt:
  `receipts/flare-qualification-20261115/numerical-diagnostic-window.json`.
- Prepared the official native-dense-activations component arm, retaining every
  KDA bound and recording resolved projection selections. The auto-control and
  its failed receipts remain. This arm is not yet GPU-tested or exported; the
  accepted serving core and 4 GiB reserve are unchanged. Local tests: 21 pass.

## 2026-11-15 — First component numerical window failed; B12X restored

- Kit 6b48619 ran on idle SM121 after both nodes passed 114 GiB free/available;
  the isolated qualification extension built without changing the serving CLI.
  Weight/scale checks passed 12/12; all 31 state-transfer cases passed (19 TP2,
  12 TP4). The original expected count 32 was corrected against pinned source
  parameters and collected XML; no case was removed.
- KDA failed unchanged relative-L2 < .01: TP2/width4 .03793176 and TP4/width6
  .02955953. Later prefix-commit assertions were not reached. The four indexer
  cases failed before replay because their old quantized-only fixture could not
  bind NVIDIA mixed-format weights. No numerical pass or adoption is claimed.
- Restored B12X at 21:45:42 UTC, smoke 5/5 at 21:46:30, original images on both
  nodes, watchdog/tailnet active; safety timer disarmed. Raw logs/XML stay private;
  sanitized receipt: `receipts/flare-qualification-20261115/numerical-first-window.json`.
- Prepared a production-factory indexer fixture and post-failure KDA stage
  observations, keeping original assertions and bounds. These follow-ups are
  not yet GPU-tested; 21 local tests pass. Serving reserve remains 4 GiB.

## 2026-11-15 — Matched reference and initial qualification preparation

- Initially registered the inactive qualification unit for 50 cases (actual
  pinned collection later established as 49) with 12 pinned upstream
  checkpoint byte-equality checks. The target CSF cases cover the default A4
  owner; A16 packing/arithmetic remains a distinct open gate. No GPU run yet.
- Replayed the exact first-trial retrieval requests on restored B12X: 13/15
  exact versus Flare 11/15. Both had neighboring-record misses; this small
  stochastic sample does not prove numerical equivalence. Sanitized receipt:
  `receipts/flare-qualification-20261115/retrieval-matched-b12x.json`.
- Started the full three-repetition exact-token B12X reference matrix as bounded
  client unit `b12x-flare-reference-bench.service`; production configuration and
  watchdog remain unchanged. Completed at 21:30:56 UTC: all 84 rows validated, 225 exact cold-prefill
  requests and 90 full-budget decode requests. Candidate comparison remains open.
- Prepared an isolated native qualification unit and a KDA operator test for
  TP2/width4 plus upstream TP4/width6 control, preserving numerical bounds. GPU
  tests were pending at preparation time. The unit includes upstream state-transfer
  cases (count and TP scope corrected above); API smoke now requires sustained-decode cancellation and observed slot
  release. Build/test only after the reference job is terminal and
  both nodes are idle under a new rollback timer.
- Corrected the temperature-zero compatibility description after Exa returned
  conflicting upstream prose: pinned native source clamps numeric zero to .95,
  rather than providing greedy decoding. Added a seventh API smoke case for
  numeric-zero acceptance and malformed-type rejection; live rerun is pending.
- Added a validated last-wins `FLARE_SERVE_RESERVE_GIB` ledger arm for serving
  only. Default and actual candidate reserve remain 4 GiB; a future 3 GiB trial
  is pre-registered in `docs/12-flare-qualification-gate.md`. Twenty-one local
  tests pass. No additional engine or reserve deployment in this follow-up.

## 2026-11-15 — Native Flare trial completed; B12X restored

- Built/exported the pinned NVIDIA checkpoint on both Sparks and served it
  through native Flare, TP2/four slots/MTP-3, loopback 8001. Cold export ~79 min;
  59 graphs/rank. API smoke 6/6; retrieval 11/15 exact, four neighboring-record
  misses, no corruption/error verdicts. Full numerical qualification remains open.
- Native KV planner reports 2,232,064 tokens, about 5% below B12X. One-rep
  exact 8k/16k c1/2/4/8 diagnostic completed; it is not the full matched speed
  matrix. No throughput improvement or production adoption claimed.
- Candidate-only cache isolation fixed permission collisions. Scoped completed
  core cache release recovered physical memory without deleting data or lowering
  the gate. Corrected an expected-shutdown/peer-failure race; 17 local tests pass.
  Lifecycle follow-up staged atomically at kit 747819f; loaded-model stop retest
  remains pending. No host driver/kernel or checkpoint change.
- B12X restored through its unit at 19:53 UTC, health 200 and smoke 5/5; both
  original image identities preserved, watchdog/tailnet active. Candidate ranks
  stopped; safety timer disarmed. Exported core retained for future windows.
- Evidence: `docs/11-flare-trial-20261115.md`,
  `receipts/flare-trial-20261115/`. PR #2 remains draft for unresolved gates.

## 2026-11-15 — Approved retired model weights removed on both Sparks

- User explicitly approved DeepSeek V4/V4.1 variants, MiMo, Inkling and previous
  GLM EXL3 removal after the storage inventory. Deleted 631 weight payload paths
  and 226 snapshot links per node; recipes, tokenizers and metadata remain.
- Recovered **1,986.35 GiB per node (3.88 TiB combined)** in this second wave.
  Free disk: head **2,836.62 GiB**, worker **2,947.48 GiB**. Retired models require
  re-download/reconstruction before reuse. Earlier cleanup receipts are historical.
- Verified the current NVIDIA GLM checkpoint's indexed file sizes/inodes and
  metadata hashes unchanged; named image tags unchanged. B12X service/watchdog
  stayed active, health HTTP 200. No candidate deployment or service restart.
- Root-owned cache files required a constrained, no-GPU cleanup container.
  Its initial 128 MiB limit caused exit 137; resumed the exact manifest with
  512 MiB and verified completion. Receipt: `receipts/retired-models-cleanup-20261115.json`.
- Separate GLM draft models, named images, stopped containers and build trees
  remain. Native Flare dependencies and full integration qualification are pending.

## 2026-11-15 — Authorized housekeeping cleared the disk gate

- Removed unused head Docker build cache, dangling images older than 30 days and
  unreferenced uv cache files. All named image tags were verified unchanged.
- Explicit user authorization then covered retired DeepSeek V4.1 EXL3 shards,
  Engram parts/assembled weights and head source shards on both nodes. Retained
  recipes/metadata; restoring these DeepSeek weights now requires re-download.
- Observed DeepSeek cleanup recovered about 592 GiB per node; free space is now
  about 850 GiB head / 961 GiB worker. Hard-linked file sizes are not additive.
  Receipt: `receipts/flare-housekeeping-20261115.json`.
- Incumbent service/watchdog remain active, health HTTP 200. GLM weights, B12X
  runtime and rollback images are preserved. Disk task removed from shared TODO;
  native dependencies, lifecycle and GPU qualification remain outstanding.

## 2026-11-15 — Flare candidate tooling; deployment prerequisite gate failed

- Added a pinned Flare/FlashInfer recipe, offline command/config renderer and
  read-only per-node readiness inspection in `scripts/flare_candidate.py`.
  Candidate root `/home/nvidia/b12x-flare`, API port 8001; incumbent unchanged.
- Added Flare speculative-counter support to the existing speed smoke, with
  missing/reset/nonfinite counter rejection and zero-draft-round reporting.
  Exact-length/concurrent prefill and native-model qualification remain pending.
- Nine local behavioral tests pass; the vLLM adapter parsed the live incumbent
  scrape. Both-node inventory is in `receipts/flare-preflight-20261115.json`.
- Head disk (~183 GiB free) fails the conservative 250 GiB build/export budget;
  both nodes lack native development prerequisites. Production remains active.
  No candidate installation, build, export, production stop or GPU comparison
  occurred. Unused-build-cache cleanup was proposed; no cache was removed.

## 2026-11-08 — b12x kit deployed; incumbent stopped

- **Deployed:** `/home/nvidia/b12x` serves `nvidia/GLM-5.3-Flash-FP4-Local`
  @ `76348ddb` on vLLM `0.1.dev21830+g8244d1c44` with FlashInfer `0.7.1`
  (`b12x` inside it, commit `91271757`), TP2, MTP-5, 1M context, 17 GiB FP8 KV.
  Image `vllm-node-b12x` = `sha256:3b5da79c…`, identical on both nodes.
- **Cutover:** incumbent `vllm-glm53fp4.service` stopped, watchdog and tailscale
  units disabled; new `vllm-b12x.service` + `vllm-b12x-watchdog.timer` +
  `vllm-b12x-tailscale.service` active and enabled. Boot to `/health` 200 in
  ~5 min; KV pool **2,350,210 tokens** (2.35× at 1M).
- **Reasoning:** requests that omit `reasoning_effort` render
  `Reasoning Effort: Max`; smoke asserts default Max and explicit low/high/max.
- **Gate:** all hard gates passed (hardened receipt `speed-20261108T135615Z`).
  Prefill 2,204–2,309 tok/s; decode c1 27.80, c2 41.74, c4 59.18, c8 58.64
  tok/s; accept length 2.49–2.57, draft accept rate 0.30–0.31 (baseline:
  27.32 / 41.10 / 61.35 / 58.79; 2.29–2.58; 0.26–0.32).
- **Receipts:** `receipts/deploy-20261108T134520Z.txt`,
  `receipts/qualification-20261108T134503Z.txt`,
  `receipts/speed-20261108T135615Z.{json,md}` (after),
  `receipts/speed-20261108T133210Z.{json,md}` (baseline).
- **Rollback:** `/home/nvidia/glm53-fp4-local` + `vllm-glm53fp4.service`
  (disabled, image and `.env` intact). Swap back = stop b12x, start old unit.
- **Memory after boot:** MemFree ~3 GiB / available ~2 GiB per node — same
  posture as the incumbent; no co-located builds while serving.

## 2026-11-08 10:11 — promoted to production; boot auto-start verified

- `vllm-b12x.service`, `vllm-b12x-watchdog.timer`, `vllm-b12x-tailscale.service`
  are enabled, linger is on, and the incumbent units are disabled.
- **Boot proof (receipt `receipts/boot-20261108-second.txt`):** both nodes
  rebooted; the head's unit started by itself at boot (10:05:01), dispatched
  worker then head (10:05:18/19), and `/health` returned 200 at uptime 403 s
  with `vllm_node` up on both nodes at the pinned digest. Tailnet endpoint 200;
  watchdog timer re-armed.
- **First boot failed and was fixed:** the new worker checkpoint check fed a
  heredoc through `ssh`, never executed it, and treated the fallback `1` as a
  missing shard, so `preflight` refused to start (the watchdog reset-failed and
  retried three times). The check is now `scripts/check_checkpoint.py`, fed to
  the worker over stdin; the failure is recorded in `spec/TODO.md` history.

## 2026-11-08 — MTP-3 adopted on the b12x kit

- Window 1 from `spec/TODO.md`. Independent variable: `num_speculative_tokens`
  5 → 3. Matched control re-run on the deployed image (the Nov 3 trial used a
  different build), 3 reps × c1/2/4/8, fixed code prompt.
- Result: c1 37.08 → 40.21 (+8.46 %), c2 +9.18 %, c4 +8.00 %, c8 +8.34 %;
  accept rate 0.47 → 0.63. Prefill 2,230–2,312 tok/s (no regression), KV pool
  unchanged at 2,350,210, smoke 5/5, content and tool calls identical at T=0.
- Watchdog disarmed for the window and re-armed; unit active, `/health` 200.
  Gate: `docs/gates/2026-11-08-mtp3.md`; receipts `receipts/decode-mtp*`,
  `receipts/parity-mtp*`, `receipts/speed-20261108T194204Z.*`.

## 2026-11-08 19:57 — MTP-3 promoted to production; boot path verified

- Production unit restarted from a real two-node power cycle: `vllm-b12x.service`
  (enabled, linger on) started by itself at 19:51:34, dispatched worker then
  head, and reached `/health` 200 at uptime 383 s.
- The recipe is rendered from `/home/nvidia/b12x/recipes/glm-5.3-flash-fp4-local.yaml`
  on every start; both ranks' argv and the resolved `SpeculativeConfig` report
  `num_spec_tokens=3`. KV pool 2,350,210; watchdog timer re-armed.
- Receipt: `receipts/prod-boot-20261109T005748Z.txt`.

## 2026-11-16 UTC — Remaining complete-target fixture prepared

- Metadata-only inspection confirms45 target layers (42 routed), vocabulary154880 and MXFP8 vocabulary-head geometry. Prepared docs/43 native TP2 RoCE target replay for65/4096-token prefill plus three decode steps with all original assertions. It remains unrun and requires docs/42 first. Corrected documentation distinguishes the42-routed-layer scale audit from full-target validation.

## 2026-11-16 UTC — Checkpoint MTP feedback gate prepared

- Added docs/51 and an isolated native-replay fixture for checkpoint embedding/norm/feedback projection at1/4/16/4096 rows on each rank. Original component bounds and unchanged arithmetic; GPU execution pending after the ABBA window. Runtime unchanged.

## 2026-11-16 UTC — Complete MTP replay gate prepared

- Added docs/52 and a five-case, two-host draft/absorption Python-versus-Rust replay fixture using checkpoint layer45. Requires exact observed stages/state and retains same-selection assertions; GPU execution remains pending after docs/51. No runtime change.

## 2026-11-16 UTC — Public generation comparison prepared

- Added docs/53 and50 frozen public chat/tool/JSON/long-passage cases, each with separate64-token probe and1024-budget semantic phase.91 local tests pass; no hardware result or numerical-equivalence claim.

## 2026-11-16 UTC — Capacity stress client prepared

- Docs/54 registers a separate4→3.875GiB reserve comparison and two concurrent exact-million-token requests with observed occupancy, cold cache and64 outputs. Two focused tests pass; controller/staging/GPU execution remain pending.

## 2026-11-16 UTC — Capacity controller frozen locally

- Docs/54 freezes the two-arm reserve controller, exact wrapper hashes and restoration of original wrapper bytes. Requires successful ABBA and closed MTP gates; new wrappers remain unstaged.93 local tests pass. Exa statistical-method follow-up retains the current ABBA decision rules unchanged.

## 2026-11-16 UTC — Numerical fixtures staged, not executed

- Staged docs/51–52 fixtures/controllers under`/home/nvidia/b12x-flare/qualification` on both Sparks and verified every manifest hash. Active ABBA runtime files remain unchanged. Both users have linger enabled; B12X remains boot owner and only the current ABBA restore timer is armed.

## 2026-11-18 — Reliability fixes deployed; capacity lever measured and disproven

- **PR #7 deployed to the runtime** (staged + `daemon-reload`, no bulk sync). Verified live: `Restart=on-failure`, `RestartPreventExitStatus=78`, `RestartSec=60`, `TimeoutStartSec=1h30`, `StartLimitBurst=8`; a real start ran **7 smoke checks with 0 failures**; per-rank `startup-memory-<invocation>/` samples written for head and worker. Boot protection is active, so a capacity shortfall now retries twice (bounded, receipt-gated) instead of parking the cluster.
- **PR #8 (proxy) merged and deployed.** The proxy used `Requires=` on the owner, so a failed start job failed the proxy and nothing retried it — it had been down ~5.5 h on 2026-11-18 while the model was healthy. Now `Wants=` (verified: `Requires` lists only implicit targets) and the watchdog ensures and reports it (`"proxy": "active"`).
- **A `config.toml` reserve trim does nothing — the knob is inert, not the idea.** Trimming `[memory] reserve` 4G → 3G moved the pool **2,371,072 → 2,363,136** (boot noise) with 11 GiB still available. The serve log shows why: `Allocate cache. 15.3 GiB · 2379008 KV tokens · limited by memory` while the plan still printed `reserve 4GiB`. The runtime reserve comes from the rendered `--memory-limit` flag, whose value is `recipe["serve_reserve_gib"]`, overridable from the `.env` key `FLARE_SERVE_RESERVE_GIB`; `config.toml` is not read for sizing. Reverted to `reserve = "4G"`; production restored at pool **2,379,008**, `health=200`.
- **Correction:** an earlier revision of this entry concluded the core was *extent-bound* and that capacity required a re-export. That was wrong — the pool is **memory-limited**, and the trial simply left the flag at `-4G`. Corrected after a Codex review flagged the claim as unsupported by the evidence.
- **Reserve arm blocked, with reasons** (Codex verdict `TRY WITH CHANGES`): the safe variant is a 512 MiB trim (`-3.5G`, projecting ~2.34M on the worst draw), but the **deployed wrapper accepts positive integers only** (`serving_reserve must be a positive integer GiB value`), so `3.5` is rejected at verify and blocks startup; and the integer `3` would take the **worker** from 2.04 GiB to ~1.0 GiB free, under the 1.5 GiB safety floor on unified memory with no OOM killer. Adopting the decimal-accepting wrapper from `main` is a pin-policy change, not a config tweak. Recorded in `spec/TODO.md`; no reserve change was left in place.

## 2026-11-19 — 1M-context retrieval qualified; prefix reuse at 1M does not work

- **Qualified the advertised 1,048,576-token context at 979,581 tokens (93%).** New harness `scripts/flare_context_retrieval.py` (PR #11): one deterministic haystack, **200 decoy codes** of identical form as hard distractors, targets at 5/50/95% depth, one query each plus a single multi-query requiring all three. Result: **all found**, multi-query returned **3/3** in 65 completion tokens, every answer `finish_reason=stop`, none truncated. Receipt `receipts/context-retrieval-1m-20261119.json`; method and limits in `docs/66-context-retrieval-1m.md`.
- **Prefix reuse does not happen at 1M, and that dominates cost.** `cached_tokens` was **0, 0, 9, 9**, so each turn repays a **~520 s prefill** (~1,888 tok/s). The engine reports **183–184 shared snapshot slots** while a 980k prefix spans ~3,830 pages, so retention capacity is the likely cause. For long-context agent sessions this outweighs any decode tuning.
- Two harness defects were found by running it, not by reading it: answer extraction produced the **empty string** (sha `e3b0c442…`) when the engine used `reasoning_content`, and `max_tokens=256` truncated answers before they began. Both fixed; `finish_reason` and a `truncated` flag now prevent either from ever being scored as a retrieval failure. Chars-per-token corrected to the measured **4.81** (an earlier 3.9 estimate under-shot the target by 19%).

- 2026-12-11 — Added a CPU-only Python 3.12 unittest workflow for pull requests and main, plus a locked Ruff dev dependency. No cluster credentials or deployment steps.
- 2026-12-11 — Corrected Flare decode counters, split-stack export and verification in the kit. Added idle per-rank evidence collection and production revision checks. Runtime deployment requires the patch catalog on both hosts.
- 2026-12-11 — Added passive native process uptime and RoCE sequence warnings to both ranks' watchdog reporting. No new restart trigger.

- 2026-12-12 — Adopted the verified measurement, provenance and passive watchdog kit from PRs #28–30 on both Sparks. Model and production pins unchanged.
- 2026-12-12 — [Warm-restart ABBA](https://github.com/Reederey87/glm53-flash-fp4-b12x-2x-dgx-spark/blob/archive/pre-housekeeping-20261216/receipts/flare-warm-restart-20261211/README.md) rejected removal of the failed sudo calls. One of two candidate starts met the pool target. Retained the original start script.
- 2026-12-12 — [Targeted prefix file advice](https://github.com/Reederey87/glm53-flash-fp4-b12x-2x-dgx-spark/blob/archive/pre-housekeeping-20261216/receipts/flare-file-advice-20261212/README.md) met the warm-pool band twice, but c1 code decode fell 4.01% and 2.93%. Restored the original startup scripts and production cache on both ranks.
- 2026-12-12 — Flare candidate readiness, production readiness and the watchdog require HTTP 200 and JSON status ok. The legacy rollback health contract is unchanged.
- 2026-12-12 — Adopted [awake health checks](https://github.com/Reederey87/glm53-flash-fp4-b12x-2x-dgx-spark/blob/archive/pre-housekeeping-20261216/receipts/flare-awake-health-20261212/README.md) on both Sparks. Recovered 6,974,464 KV and API 7/7. The c4 prose p99 event gap rose 17.41% in the comparison.
- 2026-12-12 — [Prefix payload advice](https://github.com/Reederey87/glm53-flash-fp4-b12x-2x-dgx-spark/blob/archive/pre-housekeeping-20261216/receipts/flare-prefix-payload-20261212/README.md) missed both pool checks and regressed c4 prose decode. Restored the approved kit and verified five NVMe restores.
- 2026-12-13 — Verified [COCO128](docs/70-coco128-vision-smoke.md) offline and 21 vision client and export tests per Spark at f4e9b77. Staged isolated checks under local/vision-074-20261214 on each host, cached locked dependencies on the head and snapshotted both text deployments. No live image requests yet.
- 2026-12-15 — With the owner's approval, masked the worker's idle `nvidia` user `wireplumber.service` (`~/.config/systemd/user/wireplumber.service → /dev/null`). There were zero streams, and PipeWire kept invocation `341159d4`. RssAnon fell from 641,016 KiB to 0 and MemFree rose from 2,289,812 to 2,915,804 KiB. The head is unchanged. Rollback: `systemctl --user unmask --now wireplumber.service` on the worker.
- 2026-12-16 — [Vision impact evaluation](receipts/flare-vision-eval-20261215/README.md) on 2× Spark: both cores exported with seven pinned toolchain fixes; V pool −6.1%, text speed not neutral (−2..−4% long prefill), 4K interference gap 5.23 s > 3 s. Not adopted; production stayed on C (`f754cd21` / `61367345`).
