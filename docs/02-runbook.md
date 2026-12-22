# Production runbook — Flare

Current release provenance: [`recipes/flare-production-decision-20261202.json`](../recipes/flare-production-decision-20261202.json)
and [`receipts/README.md`](../receipts/README.md) (historical Nov 2026 pause checkpoint:
[docs/63](63-production-pause-checkpoint.md)).

Active production serves `nvidia/GLM-5.3-Flash-FP4-Local` on 2× DGX Spark with native Flare
arm `f754cd21` (`flare@571a4471` + `patches/flare-mixed-prefill-cap.patch`,
`FLARE_SCHEDULER_MIXED_PREFILL_MAX_TOKENS=512`), context-parallel + row-sharded core
`61367345` (~6.9–7.2M physical GPU KV tokens), and 200 GiB/rank NVMe prefix caching with
CPU ZKV1 lossless compression.

## Image input qualification

Both shipped recipes default to `"vision": false`. Leave `image_concurrency`
absent for text, including when rolling back. The export uses
`--language-model-only` and the resolved plan records zero image slots.
Existing text recipe fingerprints remain valid.

**Keep the current core and binary text-only.** First qualify the cap-512 port
on Flare v0.7.4 (`1204b6d1`), then adopt a fresh text export with matching
ignition and frozen recipes and FlashInfer pins. Confirm [#708](https://github.com/NVIDIA/hyperflare-inference/pull/708),
#683 and #689 in that toolchain. The worker continuation fix needs both the
binary and a re-export. Save the new text core, pin, ledger and cache as the
rollback. Register the gates and get the owner's go before the vision window.

For the separate image export, change only the new text recipe's `vision` to
`true` and add `"image_concurrency": 1`. Supply an integer from 1 through
`concurrency`. Keep native dense activations enabled. Stage
[`MANIFEST.json`](../patches/MANIFEST.json) and the
[candidate patch](../patches/recipes-glm53-vision-a16.patch) under `patches/`
on both ranks. The patch targets recipes `d14ddc9c`. If the frozen pin changes,
recheck upstream and update the manifest and patch before export.

Use the preparation units. The supervisor verifies and patches temporary
copies on both ranks and checks import resolution. Only the head's export
gets `--image-concurrency 1`. The rendered argv alone skips patch staging.
Match both logged patch digests to the manifest and the new export receipt.
Check the receipt's plan for `language_model_only=false` and
`image_concurrency=1`. Neither the join command nor `flare run` takes these flags.

Before promotion verify the model advertises images, test base64 data URLs,
refusals and multi-window cache reuse, and measure text parity, memory, image
latency and interference. Include owner images, restart, drift, watchdog and
the upstream continuation tests. The 32 MiB body limit includes base64
overhead. Image slots limit simultaneous requests, not images per prompt.
If a gate fails, restore the saved text recipe, core and pin under the same
verified binary and restore the text cache before restarting through the owner.

### Binary comparison before export

Keep the incumbent core and its ledger, native arm and cache as rollback.
Snapshot both hosts before the window. Build on the stopped, idle head with
`scripts/flare_build_binary_arm.sh`, separate new lab directories, the same
verified bundle, full Flare revision and frozen kit commit. Omit the fifth
argument for the upstream build. Use `patches/flare-074-mixed-prefill-cap.patch`
as the fifth argument for the capped build. Atomically stage that patch
and the matching `patches/MANIFEST.json` **on both ranks before the build**.
Preserve the incumbent patch entry and file. Keep the cap disabled on the
pure arm by appending `FLARE_SCHEDULER_MIXED_PREFILL_MAX_TOKENS=off`.

Require distinct binary digests and opposite cap-option checks. Stage each
immutable native directory on the worker. Check both manifest and binary
hashes, then run the selected binary's `doctor` on each idle host. Verify
each rank with `flare_production.py verify --rank N` against the temporary
window pin before starting through the owner. Use the registered matched
matrix, mixed-load, capacity, restart and soak gates before adoption.

### Isolate the refreshed text and image exporter

Use the [reviewed source revisions](../receipts/flare-074-source-check-20261213/sources.json)
for the next **text** export after the binary window passes. Keep the accepted
`upstream/s5-stack` for rollback. The old `flare_prepare_recipes_env.sh` is
specific to that stack and checks out its legacy pins in place.

During the idle preparation window, stage the reviewed scripts and
[`recipes/flare-074/uv.lock`](../recipes/flare-074/uv.lock) on both ranks.
Use fresh full clones named `flare`, `flashinfer` and `hyperflare-recipes`
under `upstream/stack-074`, detached at the three recorded revisions.
The pin step also updates the upstream preparation requirement from
Pillow 12.3.0 to 13.0.0 on both refreshed arms for the
[13.0.0 security fixes](https://pillow.readthedocs.io/en/stable/releasenotes/13.0.0.html#security).
Use the new lock digest in both receipts. Keep the running rollback
environment intact.
Set the matching `flare_revision`, `flashinfer_revision` and
`hyperflare_recipes_revision` in the window recipe. Keep the qualified native
arm in the ledger. Archive the previous recipe and pin on both ranks.

Run as `nvidia` from the runtime root on each idle Spark after both memory
gates pass. The first command that changes project metadata is `pin`. Run it
once per fresh set of clones. Capture both JSON outputs in the window receipt.

```bash
set -euo pipefail
source scripts/flare_env.sh
stack="$PWD/upstream/stack-074"
py=/home/nvidia/.local/share/uv/python/cpython-3.12.14-linux-aarch64-gnu/bin/python3
uv run --offline --no-project --python /usr/bin/python3 python scripts/flare_refresh_stack.py pin "$stack"
(cd "$stack/hyperflare-recipes" && uv sync --locked --extra test --python "$py")
uv run --offline --no-project --python /usr/bin/python3 python scripts/flare_refresh_stack.py verify "$stack"
```

For source-only checks before installation, use `verify-sources`.
The full `verify` also checks installed modules and the Ignition executable.
Compare the source hashes across ranks. Retain this exact stack for the subsequent
image window. The preparation supervisor checks the native arm, import paths
and locked sources before dispatch. Verify the lock digest in the new export
receipt. Review [the dry runs and remaining checks](../receipts/flare-074-source-check-20261213/README.md)
before scheduling downtime. Returning to the original recipe selects the old
stack again.

### Image smoke on the isolated candidate

Use the head's isolated test kit and a fresh output directory. Prepare its
optional dependencies with `uv sync --locked --group vision`. Keep the memory
guard running on both ranks and exclude other clients. Record both native
identities, the observed pool and the actual mixed-load p99 from the matched
text export. Set `RUN` to a fresh public test identifier, `OUT` to the receipt
directory and `P99` to that baseline in seconds.

1. On a fresh vision cache, collect four fixed-seed single-request references.

   ```bash
   uv run --locked --group vision python scripts/flare_vision_smoke.py solo \
     --run "$RUN" --out "$OUT/solo.json"
   ```

2. Via the normal owner procedure, preserve the first cache and start the same
   candidate with empty caches on both ranks. This forces tower work on the
   concurrent replay. Run format, rejection, TTFT, interference, feature-window
   and follow-up checks.

   ```bash
   uv run --locked --group vision python scripts/flare_vision_smoke.py matrix \
     --run "$RUN" --prior "$OUT/solo.json" --baseline-p99-s "$P99" --out "$OUT/matrix.json"
   ```

3. Restart through the owner, retaining the matrix disk cache. Verify the pool
   and the presence of new `.input` records. Replay the follow-up and change the
   prefix to exercise prepared input reads even on a full KV hit.

   ```bash
   uv run --locked --group vision python scripts/flare_vision_smoke.py replay \
     --run "$RUN" --prior "$OUT/matrix.json" --out "$OUT/replay.json"
   ```

The client accepts only the local native service on port 8001. It records
hashes and client SSE delivery times. A burst may include several tokens.
The synthetic image prompts allow 64 reasoning tokens within 256 total.
The three text controls retain their 1,200-token limit without a reasoning cap.
`ttft_s` times the first streamed text or reasoning fragment. `first_content_s`
times the first nonblank final-answer fragment. This can be null for the
fixed-length text controls when they spend all tokens on reasoning. The
client hashes only final content. Image requests require visible text and
normal completion. Use the same client revision across all phases.
The client requests temperature 0.95 and seed 1234. The incumbent clamps
smaller values to 0.95. Sampling can still vary. Treat an exact-reply
mismatch as a parity failure and inspect the cache counters separately.
The 1024×768 limit is the baseline p99 plus 150 ms. The 4K maximum is 3 s.
Every text stream must advance during the image request. Check successful exit
and `passed` for each phase. A synthetic color fixture tests transport and cache
behavior. Also run the [COCO128 quality smoke](70-coco128-vision-smoke.md).
The interference gate checks both whole-stream p99 and the p99 of intervals
that overlap image work at 1024×768. The 4K maximum covers the entire stream.

## Startup, shutdown and health

Run as `nvidia` on spark1, from the runtime `/home/nvidia/b12x-flare`:

```bash
systemctl --user status b12x-flare-production.service
systemctl --user is-active b12x-flare-production-watchdog.timer b12x-flare-tailscale.service
curl --fail http://127.0.0.1:8001/health
systemctl --user stop b12x-flare-production.service
systemctl --user start b12x-flare-production.service b12x-flare-tailscale.service
```

The head owner explicitly starts the worker across `192.168.177.11` before
starting the head supervisor. Both user managers
have linger. The owner verifies the hashed approval and per-rank recipe/core pins,
the native artifact, idle memory, both ranks, API health, consistent cache geometry
and the provisional 2,300,000-token minimum, then all seven API smoke checks.
Startup receipts are `local/production-smoke-<owner-invocation>.json`.
The original 2,350,210-token qualification target remains open.

`Type=exec` on a rank means its supervisor started, not that the model is ready.
The owner dispatches a fresh worker invocation before readiness, so a retained
failure from a previous invocation is not mistaken for a new startup failure.
Readiness is bounded by 900seconds; failed ranks and ranks disappearing after
start fail promptly.
Read the owner journal first, then `logs/serve-rank0.log` and the worker log.

The existing tailnet port 8000 forwards to native loopback 8001. The API has no
application authentication; Tailscale remains the access boundary. A manual
stop respects operator intent. Starting the owner after a manual stop also
requires starting the proxy, as shown above.

## Watchdog and maintenance

The timer checks every 30seconds, requires two failed observations, and may
restart an active owner at most three times per six hours. Attempts survive
reboot in `local/production-watchdog/state.json`. It never resurrects a manually
stopped, disabled, failed or currently starting owner.

A **failed startup** is recovered by the unit itself, not by the watchdog. When a
start fails only because the observed cache pool is below the approved gate,
`flare_production.py` records the attempt and exits 75, and `Restart=on-failure`
retries after 60 seconds. Two retries per six hours are persisted in
`local/production-startup-retry/state.json`; the next failure exits 78, which
`RestartPreventExitStatus=78` makes terminal, so the owner stays failed for
operator diagnosis. Every other startup failure also
exits 78 and is never retried: a restart may only ever be authorised by the
persisted retry budget. Do not clear either budget to loop.

### Alerts

Each tick also collects alert conditions and sends one de-duplicated message per
change: a condition is announced when it is raised and when it clears, and an
event (a new log line, a counter that grew, a dispatched restart) once. The rules
live in `scripts/flare_alerts.py`:

- the owner failed or inactive without the maintenance marker; the restart budget
  exhausted; `/metrics` not answering while healthy;
- MemFree under 1.5 GiB (the window stop floor) or MemAvailable at or under
  2 GiB on either rank;
- the prefix store at 70% or 85% of its limit on either rank (upstream
  NVIDIA/hyperflare-inference#1232 can stop the server at the limit);
- new rank-log lines for RoCE faults (sequence exhaustion, the GB10 transport
  timeout, failed RDMA writes), prefix-store backlog or drain errors, and the
  GLM tool-call abort (#1131);
- a rail down or off MTU 9000, or new rail errors or carrier changes;
- growth of the KV codec or host-cache store/fetch failure counters;
- batch-1 decode under 32 tok/s at healthy acceptance, the same rule as
  `monitoring/flare-alerts.yml`;
- a pool under 95% of the decision's `observed_kv_tokens`, when the decision
  records it. The hard start floors are unchanged.

Every message is a journal line starting `{"alert": true`. To also push it, put
one `https://` URL in `local/alert-endpoint` (mode 600). The message is POSTed as
plain text with a `Title` header, which ntfy accepts as is. A failed delivery is
retried on the next tick. Maintenance and a disabled owner send nothing.

### Emergency: prefix store at its limit (owner go required)

Use this only after a `prefix_store_85pct` alert or a backlog/drain event, and only
with the owner's go. It costs a cold prefix cache; the moved store is kept.

```bash
cd /home/nvidia/b12x-flare && touch local/production-maintenance
systemctl --user stop b12x-flare-production-watchdog.timer b12x-flare-production.service
# both ranks, each in its own runtime tree; same timestamp on both
ts=$(date -u +%Y%m%dT%H%M%SZ)
mv -T prefix-cache "local/prefix-cache-aside-$ts" && mkdir prefix-cache
ssh nvidia@192.168.177.11 "cd /home/nvidia/b12x-flare && mv -T prefix-cache local/prefix-cache-aside-$ts && mkdir prefix-cache"
rm local/production-maintenance
systemctl --user start b12x-flare-production.service b12x-flare-production-watchdog.timer
```

Do not copy a store from one rank to the other: each holds rank-specific records.

For planned work, create `local/production-maintenance`, stop the watchdog timer,
and stop the owner. Remove that marker before an intentional owner start and
restart the timer after health/smoke. Atomically stage scripts and append `.env`
changes; never overwrite a script while it is executing. Preserve snapshots,
exact fingerprints and a verified rollback for every future window.

## Startup memory and client contention

Flare sizes the KV pool from `MemAvailable`, and on an integrated GB10 that figure
includes reclaimable page cache, so the pool a start obtains depends on cache state
as much as on the release. Two consequences, both handled by the start path:

- **Check memory on both ranks.** Startup advises the kernel to release eligible
  file pages and waits for free and available memory. There is no privileged
  cache flush. [Warm restarts](https://github.com/Reederey87/glm53-flash-fp4-b12x-2x-dgx-spark/blob/archive/pre-housekeeping-20261216/receipts/flare-warm-restart-20261211/README.md)
  have yielded around 1–2% fewer KV tokens than a cold boot. Compare
  `MemAvailable`, `Cached`, `MemFree` and `min_free_kbytes` in the readiness
  receipt before attributing a pool change to the binary.
- **The smoke tolerates traffic.** `cancel_and_recover` needs an idle server; it
  waits up to `--cancel-wait` seconds (180 in the start path) instead of 10, so a
  stray client request cannot fail a boot. Contention still fails the check rather
  than passing silently — it just gets a realistic window first.

Do not run load against the owner while it is `activating`.

## Controlled rollback to B12X

Keep the original B12X image `sha256:3b5da79c42ed4204440cfb07c6de1eba46441d5cba6b57d5428d44e60c10d0ed`
on both nodes and `/home/nvidia/b12x` intact. For an intentional rollback:

```bash
systemctl --user disable --now b12x-flare-production-watchdog.timer b12x-flare-tailscale.service
systemctl --user disable b12x-flare-production.service
systemctl --user stop b12x-flare-production.service
systemctl --user enable vllm-b12x.service vllm-b12x-watchdog.timer vllm-b12x-tailscale.service
/bin/bash /home/nvidia/b12x-flare/scripts/flare_restore.sh
systemctl --user start vllm-b12x-watchdog.timer vllm-b12x-tailscale.service
/home/nvidia/.local/bin/uv run --offline --no-project --python /usr/bin/python3 /home/nvidia/b12x/scripts/smoke.py --base http://127.0.0.1:8000
```

Verify original image IDs on both nodes and fresh 5/5 before declaring rollback
complete. This rollback is manual only. The automatic adoption fallback
(`flare_production_rollback.sh`, its service, deadline timer and immediate
restore unit) was retired on 2026-12-21. A bug made it read "not due yet" as
"due", and it would have handed production back to B12X. The production rollback
from V is the fenced `switch.sh revert` in the vision deploy kit.
The [historical B12X runbook](64-b12x-rollback-runbook.md) describes that engine.

## Resume research

Read docs/63 and the ignored canonical `spec/TODO.md`. Rebase old controllers
onto the current Flare owner, register a new gate and rollback, and perform Exa
MCP lookup plus local source review before critical changes. Do not run the
staged warmup or capacity windows blindly. Do not change host driver/kernel.

## A/B arm receipts

Stage the catalog `patches/MANIFEST.json` alongside any selected runtime patch on **both**
hosts before updating the verification scripts. A refreshed binary with a patch must
match the catalog path and digest. Production also checks the binary revision against
the approved decision. A candidate can use a different revision.

During an approved window, after stopping both ranks and passing the idle memory
gate, collect one pre-launch receipt per host. Use a new directory for every launch.
Run from the runtime root, with the selected arm already in the ledger.

```bash
source scripts/flare_env.sh
uv run --offline --no-project --python upstream/s5-stack/hyperflare-recipes/.venv/bin/python \
  scripts/flare_arm_evidence.py --rank "${rank:?}" --out "${window:?}/rank-$rank.json"
```

Copy the worker receipt to the head. For each Flare A/B measurement pass
`--arm-evidence "$window/rank-0.json" "$window/rank-1.json"` to `flare_bench.py` and
`decode_bench.py`. Omission is for standalone diagnostics only. Keep both original
receipts. Check the launched binaries, cores and boot IDs before interpreting rates.
The probe times seven 4 GiB reads with a CUDA reduction and reports effective GB/s.
The relaunch count uses prior systemd rank starts this boot, including failed starts
that reached the supervisor. Manual launches and rotated journal history can bias it.
Wire layouts come from the first value of Helios parallel `wire.rs::layout` at the
manifest revision. The core ID selects the exported proxy ABI. Audit new IDs before
adding them to the tables. Stream p99 is the nearest-rank gap between output events,
which can contain multiple tokens under speculation.

Split exports use the recipes project's uv environment and the matching sibling
engine's Cargo manifest. A lockless Python project needs an immutable FlashInfer
source or a path to the pinned clean sibling. Keep the resulting uv.lock and
`local/build.sha256` together. Preserve prior build evidence before rebuilding.

### RoCE warning on the ABI-14 release

The watchdog's `roce` array records native process uptime per rank, plus each
rank's memory, prefix-store size, rail counters and new log events. Above seven
days, plan a maintenance restart. A `CRITICAL` observation means the current boot
journal or an active rank log contains a sequence exhaustion error. Check timestamps
and both ranks before intervening, since append-only logs can retain an earlier
failure. An unavailable measurement is a probe fault. Neither observation initiates
a heal. To collect just the observations, run
`uv run --offline --no-project --python /usr/bin/python3 scripts/flare_watchdog.py --roce-report`
on the head. Keep the watchdog at the same path on both hosts.

### Readiness for sleep-capable runtimes

Native Flare can return HTTP 200 while sleeping. The candidate supervisor,
owner and watchdog require a JSON object with `status` equal to `ok`.
For a manual check, use `curl -fsS http://127.0.0.1:8001/health | jq -e '.status=="ok"'`.
Use the existing maintenance marker and disable periodic checks before a
planned pause. This JSON requirement applies only to Flare. Preserve the
empty-body HTTP 200 check on the legacy rollback port.
