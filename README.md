# b12x — GLM-5.3-Flash-FP4-Local on 2× NVIDIA DGX Spark

Production deployment kit for serving the full **320B MoE (18B active) `nvidia/GLM-5.3-Flash-FP4-Local`**
model at **1,048,576-token context** on **two NVIDIA DGX Spark (GB10 / SM121)** nodes over
dual-rail ConnectX-7 RoCEv2 using the native **NVIDIA Flare** engine.

- **~6.7–7.2M GPU KV tokens** across 2× 128 GB boxes, depending on the boot (**~3×** stock non-CP capacity; KV room for about six 1M contexts behind 4 serving slots; **2× 1M concurrent cold admission** verified with zero preemptions or OOMs)
- **44.3 tok/s** single-stream decode · **162.1 tok/s** aggregate at 4 concurrent · **160.2 tok/s** at 8 concurrent (fixed MTP-3)
- **2,353–2,538 tok/s** cold prefill (8k–128k, `c1–c8`) · **980k-token cold exact retrieval in 466.4 s (2,100 tok/s)**
- **−59% mixed-load decode p99 ITL** (`1,430 → 585 ms`) and **−73% max ITL** (`2,576 → 689 ms`) via decode-aware prefill chunk capping with **0% tax** on pure decode or pure prefill
- **200 GiB/rank persistent NVMe prefix cache + CPU ZKV1 lossless compression** (`−31.3%` disk footprint ≈ 291 GiB raw equivalent, **0.685 s** 128k cross-restart restore, **99.05%** multi-turn agent cache hit rate, 0 GPU VRAM overhead)
- **Turnkey production ops:** strict `.env` schema validation, SHA-256 cluster drift checker, reboot-persistent `systemd --user` units with linger, bounded watchdog with passive GB10 TPS-decay detection, Prometheus alert rules, and rollback to prior Flare arms and cores

## Status

- **Provisional production** since 2026-11-16, refreshed adoption record 2026-12-02
  ([`recipes/flare-production-decision-20261202.json`](recipes/flare-production-decision-20261202.json)).
  Full qualification is still incomplete; see [`docs/63`](docs/63-production-pause-checkpoint.md).
- The KV pool is sized at each start from free memory. Restores on 2026-12-13, 2026-12-15 and
  2026-12-16 recorded 6,990,336, 6,783,488 and 6,688,256 tokens.
- **Not in production:** the Flare v0.7.4 export stack, which needs pinned FlashInfer and recipe
  fixes, and image input on top of it. Image input was evaluated on 2026-12-16 and not adopted:
  text speed was not neutral, and a 4K image stalled concurrent text for 5.2 s
  ([receipt](receipts/flare-vision-eval-20261215/README.md)). The stock v0.7.4 binary was rejected
  for an ~11% cold 8k prefill loss ([receipt](receipts/flare-074-abba-20261214/README.md)).
  Production stays text-only.

---

## Why Use This Kit

Running a 320B MoE with a 1M context window on two 121 GiB unified-memory GB10 nodes hits tight
allocator, RoCE, scheduling, and tail-latency cliffs. Every knob in this kit was A/B tested on
live 2× DGX Spark hardware and backed by receipts, archived at the
[`archive/pre-housekeeping-20261216`](https://github.com/Reederey87/glm53-flash-fp4-b12x-2x-dgx-spark/tree/archive/pre-housekeeping-20261216/receipts) tag and linked inline below:

| Metric | Legacy vLLM-B12X (Nov 2026) | Initial Flare Release (Nov 18) | **Current Kit (Dec 2026)** | Improvement vs Initial Flare |
|---|---:|---:|---:|---|
| Physical GPU KV pool | ~2.35M | ~2.35M | **6.69M – 7.18M** | **~3.0×** (CP + row-sharding) |
| Decode `c1` / `c4` / `c8` (tok/s) | 40.2 / — / 79.4 | 43.0 / 101.1 / 99.1 | **44.3 / 162.1 / 160.2** | **+60% @ c4, +62% @ c8** |
| 980k cold exact retrieval | — | 521.4 s (1,879 tok/s) | **466.4 s (2,100 tok/s)** | **−55.0 s (−10.6%)** |
| Simultaneous 2× 1M cold load | — | — | **Pass (0 preempt, 0 OOM)** | Unlocked by DCP (`page_tokens=512`) |
| Mixed-load decode p99 ITL | — | 1,430 ms (uncapped `balanced`) | **585 ms** (`cap=512`) | **−59.0%** (max ITL **−73.2%**) |
| 128k cross-restart prefix restore | None | None | **0.685 s** (NVMe + CPU ZKV1) | **~82×–321×** faster warm resume |
| Persistent prefix cache capacity | None | None | **200 GiB/rank (~291 GiB raw)** | Survives restarts & 168h TTL |

### Why `nvidia/GLM-5.3-Flash-FP4-Local`?

- **Quantization-aware distillation, not naive rounding.** Trained with Model Optimizer
  (`modelopt v0.47.0`, FP4 QAD 1.0) against a BF16 teacher — MoE experts in NVFP4 with routers,
  shared experts, dense MLPs, and norms adapted to compensate, and attention/dense paths in
  FP8/MXFP8.
- **Published near-lossless accuracy.** GPQA Diamond 92.1% → **91.3%**, ToolEvalBench
  91.9% → **92.4%** vs BF16, validated specifically for 2× DGX Spark 128 GB.
- **Engineered for two Sparks.** On 2× GB10, exported context-parallel + row-sharded weights take
  only **84.79 / 84.65 GiB per rank**, leaving generous headroom for ~7M GPU KV tokens without
  touching host swap or degrading decode throughput.

---

## Measured Performance

All numbers below come directly from the active production release: Flare arm `f754cd21`
(`flare@571a4471` + [`patches/flare-mixed-prefill-cap.patch`](patches/flare-mixed-prefill-cap.patch),
`balanced`, `--scheduler-mixed-prefill-max-tokens 512`), core `61367345` (`gb10-tp2-202612020406`,
`--context-parallel --row-shard-prefill --row-shard-attention`, `B12X_W4A16_A4_PREFILL=1`),
TP2 / 4 slots / fixed MTP-3 / `-4G` reserve / 200G NVMe prefix cache + CPU ZKV1.

### 1. Pure Decode Throughput (200 tokens, 3 reps; measured with the since-archived `decode_bench.py`)

| Concurrency | Aggregate tok/s | Per-request tok/s | Receipt |
|---|---:|---:|---|
| 1 | **44.32** | 44.39 | [`decode-s10-cap1024`](https://github.com/Reederey87/glm53-flash-fp4-b12x-2x-dgx-spark/blob/archive/pre-housekeeping-20261216/receipts/flare-s10-mixed-20261202/decode-cap1024/decode-s10-cap1024-20261202T055135Z.json) |
| 2 | **86.33** | 43.25 | [`decode-s10-cap1024`](https://github.com/Reederey87/glm53-flash-fp4-b12x-2x-dgx-spark/blob/archive/pre-housekeeping-20261216/receipts/flare-s10-mixed-20261202/decode-cap1024/decode-s10-cap1024-20261202T055135Z.json) |
| 4 | **162.08** | 40.60 | [`decode-s10-cap1024`](https://github.com/Reederey87/glm53-flash-fp4-b12x-2x-dgx-spark/blob/archive/pre-housekeeping-20261216/receipts/flare-s10-mixed-20261202/decode-cap1024/decode-s10-cap1024-20261202T055135Z.json) |
| 8 *(4-slot cap)* | **160.16** | 40.12 | [`decode-s10-cap1024`](https://github.com/Reederey87/glm53-flash-fp4-b12x-2x-dgx-spark/blob/archive/pre-housekeeping-20261216/receipts/flare-s10-mixed-20261202/decode-cap1024/decode-s10-cap1024-20261202T055135Z.json) |

### 2. Cold Prefill Throughput (`8k–128k × c1–c8`, unique uncached prompts)

Aggregate prefill throughput (`sum(prompt_tokens) / max(ttft_s)`), median across reps
([`speed-smoke-s9-rowshard.jsonl`](https://github.com/Reederey87/glm53-flash-fp4-b12x-2x-dgx-spark/blob/archive/pre-housekeeping-20261216/receipts/flare-s9-rowshard-20261202/speed-smoke-s9-rowshard.jsonl)):

| Prompt Length | c1 (tok/s) | c2 (tok/s) | c4 (tok/s) | c8 (tok/s, 4-slot cap) |
|---|---:|---:|---:|---:|
| 8k (8,192) | **2,537.9** | 2,272.1 | 2,408.6 | 2,434.4 |
| 16k (16,384) | 2,319.1 | 2,121.1 | 2,415.8 | **2,459.8** |
| 32k (32,768) | 2,404.2 | 2,418.4 | 2,429.5 | **2,430.4** |
| 64k (65,536) | 2,371.6 | 2,446.4 | **2,453.3** | 2,434.7 |
| 128k (131,072) | 2,353.2 | **2,435.2** | 2,417.0 | 2,420.3 |

Pure cold `c1` prefill on the active `f754cd21` binary matches to within noise
(`2,531.6 / 2,273.8 / 2,500.2 / 2,363.6 / 2,425.9 tok/s` — [`prefill-c1-cap1024.jsonl`](https://github.com/Reederey87/glm53-flash-fp4-b12x-2x-dgx-spark/blob/archive/pre-housekeeping-20261216/receipts/flare-s10-mixed-20261202/prefill-c1-cap1024.jsonl)),
confirming **0% tax** when no decoders are active.

### 3. Mixed-Load Tail Latency Control (`--scheduler-mixed-prefill-max-tokens`)

When a heavy prefill arrives alongside active decoding streams, `patches/flare-mixed-prefill-cap.patch`
dynamically caps prefill tokens per step **only while decoders are running**. Operators can tune
between all three points via `.env` with zero rebuild
([`flare-s10-mixed-20261202/`](https://github.com/Reederey87/glm53-flash-fp4-b12x-2x-dgx-spark/tree/archive/pre-housekeeping-20261216/receipts/flare-s10-mixed-20261202)):

| Setting (`FLARE_SCHEDULER_MIXED_PREFILL_MAX_TOKENS`) | `decode_overlap` p99 ITL | `decode_overlap` max ITL | `decode1` elapsed | `unequal_burst` 4k TTFT | Pure Decode / Pure Prefill |
|---|---:|---:|---:|---:|---|
| `off` (uncapped 4096) | 1,430 ms | 2,576 ms | 34.58 s | 3.23 s | Baseline |
| `1024` | 759 ms *(−46.9%)* | 802–823 ms *(−68.5%)* | 34.08 s | 3.39 s | 0% regression |
| **`512` (production default)** | **585–587 ms *(−59.0%)*** | **689 ms *(−73.2%)*** | **28.86 s *(−16.5%)*** | **1.73 s *(−46.4%)*** | **0% regression** |

### 4. Long-Context, Prefix Cache, Agent Cohort & Quality

| Benchmark | Result | Receipt |
|---|---|---|
| **980k cold exact retrieval** (`979,545` tokens, 200 decoys, depth 0.5) | **PASS** — `466.44 s` (**2,100 tok/s**), exact needle, `finish_reason=stop` | [`retrieval-980k-s9-rowshard.json`](https://github.com/Reederey87/glm53-flash-fp4-b12x-2x-dgx-spark/blob/archive/pre-housekeeping-20261216/receipts/flare-s9-rowshard-20261202/retrieval-980k-s9-rowshard.json) |
| **Simultaneous 2× 1M cold admission** | **PASS** — 0 preemptions, 0 OOMs, steady memory headroom | [`capacity-stress-2x1m-s6-cp.jsonl`](https://github.com/Reederey87/glm53-flash-fp4-b12x-2x-dgx-spark/blob/archive/pre-housekeeping-20261216/receipts/flare-s6-cp-20261201/capacity-stress-2x1m-s6-cp.jsonl) |
| **Multi-turn agent cohort** (4 concurrent agents × 3 rounds + 1-offs) | **99.05%** follow-up cache hit, **0.210 s** median TTFT, **92.1 ms** max p99 ITL, **2.68** mean spec accept len (pos1 `82.6%` / pos2 `53.2%` / pos3 `34.5%`) | [`agent-cohort-s9-rowshard.json`](https://github.com/Reederey87/glm53-flash-fp4-b12x-2x-dgx-spark/blob/archive/pre-housekeeping-20261216/receipts/flare-s9-rowshard-20261202/agent-cohort-s9-rowshard.json) |
| **NVMe prefix cache + CPU ZKV1** (200 GiB/rank, `168h` TTL) | **−31.34%** NVMe footprint (~291 GiB raw equiv), **0.685 s** 128k restore across restart, 0 GPU VRAM overhead | [`flare-s2b-compression-20261201/cpu/`](https://github.com/Reederey87/glm53-flash-fp4-b12x-2x-dgx-spark/tree/archive/pre-housekeeping-20261216/receipts/flare-s2b-compression-20261201/cpu) |
| **100-item public generation quality** | **44/50** (64-tok) · **49/50** (1024-tok, 0 exhausted) | [`generation-s9-rowshard.jsonl`](https://github.com/Reederey87/glm53-flash-fp4-b12x-2x-dgx-spark/blob/archive/pre-housekeeping-20261216/receipts/flare-s9-rowshard-20261202/generation-s9-rowshard.jsonl) |
| **Cold boot KV pool stability** (2× cold restarts, graceful exit-0 both ranks) | Boot 1: **7,180,800** tokens · Boot 2: **6,902,784** tokens · Live prod: **6,879,232** tokens | [`cold-boots-2x.json`](https://github.com/Reederey87/glm53-flash-fp4-b12x-2x-dgx-spark/blob/archive/pre-housekeeping-20261216/receipts/flare-s9-rowshard-20261202/cold-boots-2x.json) |
| **7-check API & contract smoke** | **7/7 PASS** (chat, streaming, tools, reasoning `Max`/`low`/`high`, JSON schema, cancel/recover, health) | [`api-smoke-cap512.json`](https://github.com/Reederey87/glm53-flash-fp4-b12x-2x-dgx-spark/blob/archive/pre-housekeeping-20261216/receipts/flare-s10-mixed-20261202/api-smoke-cap512.json) |

---

## Pinned Production Stack

| Component | Pin / Value |
|---|---|
| Hardware | 2× NVIDIA DGX Spark (GB10 / SM121, 121 GiB unified memory each), dual-rail ConnectX-7 QSFP RoCEv2 (MTU 9000) |
| OS / Driver / Kernel | DGX OS 7.6.0 (Ubuntu 24.04 aarch64), driver `580.178.04`, kernel `7.0.0-1025-nvidia` *(avoid `610.43.02` / `7.0.0-1019-nvidia`)* |
| Checkpoint | `nvidia/GLM-5.3-Flash-FP4-Local` @ `76348ddb2be2e35e39ecfc00e75dc07703f4f3d5` (~166 GiB) |
| Native Flare Binary | `flare@571a4471` + [`patches/flare-mixed-prefill-cap.patch`](patches/flare-mixed-prefill-cap.patch) → arm `f754cd21`, `binary_sha256: 9589d250...` |
| Export Toolchain | `hyperflare-recipes@339ca580`, `flashinfer@e34540cc7`, `B12X_W4A16_A4_PREFILL=1` (both ranks) |
| Exported Core | `61367345` (`gb10-tp2-202612020406`, `84.79 / 84.65 GiB`, `--context-parallel --row-shard-prefill --row-shard-attention`) |
| Serving Contract | TP2 · 4 slots · fixed MTP-3 (`--no-mtp-adaptive-verification`) · chunk `4096` · `balanced` · mixed prefill cap `512` · `-4G` reserve |
| Prefix Cache | 200 GiB/rank NVMe (`--prefix-cache-memory 0`, `--prefix-cache-max-age 168h`, `--lossless-kv-compression cpu`) |
| API Endpoints | Head loopback `http://127.0.0.1:8001/v1` · Tailscale proxy `http://<tailnet-ip>:8000/v1` |
| Sampling / Reasoning | `temperature=1.0`, `top_p=0.95`, omitted `reasoning_effort` → `Max` (`low`/`high`/`max` supported) |

---

## Quick-Start Deployment Guide (Fresh 2× DGX Spark Cluster)

### Prerequisites (Both Nodes)

1. Two DGX Spark nodes wired over QSFP (this kit defaults to `192.168.177.10` head / `192.168.177.11` worker; passwordless SSH from head → worker as the cluster user, e.g. `nvidia`).
2. `uv`, Rust toolchain (`rustc` + `cargo`), CUDA 13.0, and the checkpoint cached under `~/.cache/huggingface/hub` on both nodes (`nvidia/GLM-5.3-Flash-FP4-Local` @ `76348ddb2be2e35e39ecfc00e75dc07703f4f3d5`).
3. Unified-memory watermark pinned identically on **both** nodes:
   ```bash
   sudo sysctl -w vm.min_free_kbytes=1048576
   echo 'vm.min_free_kbytes = 1048576' | sudo tee /etc/sysctl.d/90-dspark-oom.conf
   ```
4. Enable `systemd --user` linger on **both** nodes so services auto-start after reboot without a login session:
   ```bash
   sudo loginctl enable-linger "$USER"
   ```

### Step 1 — Clone the Kit & Configure `.env` (Both Nodes)

```bash
git clone https://github.com/Reederey87/glm53-flash-fp4-b12x-2x-dgx-spark /home/nvidia/b12x-flare
cd /home/nvidia/b12x-flare
cp env.example .env
# If your QSFP IPs, user, or runtime_root differ from defaults, update recipes/flare-glm53.json
# (add head_host / worker_host there if your hostnames are not spark-a183 / spark-7829)
# and the WorkingDirectory/ExecStart paths in systemd/b12x-flare*.service on both nodes.
```

Check host readiness (platform, free disk and memory, build tools, pinned Flare checkout and locks,
checkpoint shards, GB10 driver, no active incumbent) before building. The command
prints blockers and exits non-zero while any remain:

```bash
uv run python scripts/flare_candidate.py preflight --rank 0
```

### Step 2 — Build the Flare Binary Arm

Production runs arm `f754cd21`: upstream `flare@571a44712a281dd2b523585ad57a8811405d063d` with the
mixed-prefill-cap patch. An arm is the directory `native/<arm>/` holding the `flare` binary and a
`manifest.json`; `<arm>` is the SHA-256 of that manifest, and the launcher checks the manifest
digest, the binary digest, the Cargo lock digests and the patch digest against `patches/MANIFEST.json`.
A rebuilt binary has its own digest, so a rebuild gets a new arm ID:

```bash
# In your flare source checkout at commit 571a44712a281dd2b523585ad57a8811405d063d:
sha256sum /home/nvidia/b12x-flare/patches/flare-mixed-prefill-cap.patch
# Expect: 5459b44d7011a4951ebfe11dd1b57cbb3089f06f5bc5f0af5ed64145778ed252
git apply /home/nvidia/b12x-flare/patches/flare-mixed-prefill-cap.patch
cargo test --manifest-path helios/Cargo.toml --lib
cargo test --manifest-path flare-cli/Cargo.toml --lib
cargo build --release --manifest-path flare-cli/Cargo.toml --bin flare

# Write the arm manifest, derive the arm ID from it, install on both nodes:
uv run --no-project python - <<'PY'
import hashlib, json
from pathlib import Path
d = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
patch = "/home/nvidia/b12x-flare/patches/flare-mixed-prefill-cap.patch"
manifest = {"schema": 1, "kind": "upstream-binary-refresh",
            "flare_binary_revision": "571a44712a281dd2b523585ad57a8811405d063d",
            "binary_sha256": d("flare-cli/target/release/flare"),
            "lock_sha256": {n: d(n) for n in ("helios/Cargo.lock", "flare-cli/Cargo.lock")},
            "patch_path": "patches/flare-mixed-prefill-cap.patch", "patch_sha256": d(patch),
            "supports_mixed_prefill_cap": True}
Path("manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
PY
ARM=$(sha256sum manifest.json | cut -c1-64)
mkdir -p "/home/nvidia/b12x-flare/native/$ARM"
cp flare-cli/target/release/flare manifest.json "/home/nvidia/b12x-flare/native/$ARM/"
rsync -av "/home/nvidia/b12x-flare/native/$ARM/" "192.168.177.11:/home/nvidia/b12x-flare/native/$ARM/"
echo "FLARE_NATIVE_ARM=$ARM"   # append to .env on both nodes; use it as native_arm in Step 3
```

*(Don't need the mixed-load cap? Skip `git apply`, drop `patch_path`, `patch_sha256` and
`supports_mixed_prefill_cap` from the manifest, and set `FLARE_SCHEDULER_MIXED_PREFILL_MAX_TOKENS=off` in `.env`.)*

### Step 3 — Export & Sign the TP2 Context-Parallel + Row-Sharded Core

With `hyperflare-recipes@339ca580` and `flashinfer@e34540cc7` installed in the export venv
(see [`docs/07-flare-candidate.md`](docs/07-flare-candidate.md)), export the signed TP2 core with
`B12X_W4A16_A4_PREFILL=1` on **both** ranks simultaneously. `scripts/flare_candidate.py` renders the
exact per-rank export command from `recipes/flare-glm53.json` (`--context-parallel --row-shard-prefill --row-shard-attention`):

```bash
cd /home/nvidia/b12x-flare
# Inspect exact per-rank prepare/export commands:
uv run python scripts/flare_candidate.py render --rank 0
uv run python scripts/flare_candidate.py render --rank 1
```

Once exported, record `local/accepted-core.json`, copy `recipes/flare-production-decision-20261202.json`
to `local/production-decision.json` (updating `native_arm`, `binary_sha256` and `core_primary_sha256` if rebuilt),
and generate `local/production-pin.json` on both nodes. Verify both ranks pass before starting:

```bash
uv run --offline --no-project --python /usr/bin/python3 scripts/flare_production.py verify --rank 0
ssh 192.168.177.11 'cd /home/nvidia/b12x-flare && ~/.local/bin/uv run --offline --no-project --python /usr/bin/python3 scripts/flare_production.py verify --rank 1'
```

### Step 4 — Install `systemd --user` Units & Enable Auto-Start on Reboot

On **head** (`spark1`):

```bash
mkdir -p ~/.config/systemd/user
cp systemd/b12x-flare@.service \
   systemd/b12x-flare-production.service \
   systemd/b12x-flare-production-watchdog.service \
   systemd/b12x-flare-production-watchdog.timer \
   systemd/b12x-flare-tailscale.service \
   ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now b12x-flare-production.service \
                              b12x-flare-production-watchdog.timer \
                              b12x-flare-tailscale.service
```

On **worker** (`spark2`):

```bash
mkdir -p ~/.config/systemd/user
cp systemd/b12x-flare@.service ~/.config/systemd/user/
systemctl --user daemon-reload
```

Because `Linger=yes` is enabled on both nodes, on every reboot `b12x-flare-production.service`
automatically waits for idle memory (`>= 90 GiB` free / `>= 100 GiB` available), verifies pins,
launches rank 1 on the worker and rank 0 on the head, checks KV pool geometry, runs the 7-check
API smoke, brings up the Tailscale proxy, and arms the watchdog timer.

### Step 5 — Query the API

```bash
curl --fail http://127.0.0.1:8001/health
curl --fail http://127.0.0.1:8001/v1/models
curl --fail http://127.0.0.1:8001/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{
    "model": "nvidia/GLM-5.3-Flash-FP4-Local",
    "messages": [{"role": "user", "content": "Explain tensor parallelism briefly."}],
    "max_tokens": 512
  }'
```

Omit `reasoning_effort` for the checkpoint's **Max** default (`low` / `high` / `max` are also supported).
Access is bounded by loopback (`:8001`) or Tailscale (`:8000`) — see [`docs/67-tailscale-client-access.md`](docs/67-tailscale-client-access.md).

---

## Tuning, Monitoring & Operations

### Tuning Mixed-Load Latency Without Rebuilding

`.env` is an append-only, last-wins ledger validated by `scripts/flare_config.py` (unknown `FLARE_*`
keys fail closed). To switch mixed-load responsiveness, append a line to `.env` on **both** nodes
and restart the owner:

```bash
# 512 (default, lowest decode tail latency) | 1024 (balanced) | off (max prefill burst)
echo 'FLARE_SCHEDULER_MIXED_PREFILL_MAX_TOKENS=1024' >> /home/nvidia/b12x-flare/.env
```

### Day-to-Day Commands

```bash
# Status, logs, and live watchdog check
systemctl --user status b12x-flare-production.service b12x-flare-production-watchdog.timer b12x-flare-tailscale.service
journalctl --user -u b12x-flare-production.service -n 40
uv run --offline --no-project --python /usr/bin/python3 scripts/flare_watchdog.py

# Verify zero file drift between git repo, head, and worker
uv run python scripts/flare_drift_check.py

# Run the local unit test suite
uv run python -m unittest discover -s tests

# Clean stop / start (a manual stop is respected by the watchdog)
systemctl --user stop b12x-flare-production.service
systemctl --user start b12x-flare-production.service b12x-flare-tailscale.service
```

### Monitoring & Operational Notes

- **Prometheus alerts:** Ready-to-load alert rules live in [`monitoring/flare-alerts.yml`](monitoring/flare-alerts.yml)
  (KV pool floor, prefix-cache eviction/drop anomalies, MTP acceptance drop, passive TPS decay).
- **Watchdog bounds:** Checks every 30 s, requires 2 consecutive failed probes, heals at most 3
  times per 6 hours (persisted across reboots), and passively monitors batch-1 TPS decay.
- **GB10 long-uptime / warm-reboot slowdown:** On GB10 hardware, decode throughput can decay 25–40%
  after long uptime or warm `reboot` while clocks still read normal. A full **AC power cycle**
  restores full speed — see [`docs/65-tps-regression-ac-cycle.md`](docs/65-tps-regression-ac-cycle.md).
- **Rollback:** the prior pure-upstream Flare arm `39eaeabd` and earlier exported cores stay on the
  Sparks ([`docs/02-runbook.md`](docs/02-runbook.md)). The legacy vLLM-B12X service still runs from
  `/home/nvidia/b12x` on the head ([`docs/64`](docs/64-b12x-rollback-runbook.md)); its launch files
  left this repository and remain at the archive tag. Never run two owners at the same time.

---

## Repository Layout

```text
recipes/         pinned model/toolchain recipe (flare-glm53.json) & production decision records
patches/         surgical upstream patches + SHA-256 MANIFEST.json
scripts/         Flare rank runner, production owner, strict config parser, watchdog, drift checker, benchmarks
systemd/         reboot-persistent owner, watchdog and tailscale proxy
monitoring/      Prometheus alert rules (flare-alerts.yml)
receipts/        receipts that open work depends on (v0.7.4 source pins, arm P build); the rest are archived
docs/            architecture, runbooks, A/B gate protocols, and qualification history (see docs/INDEX.md)
tests/           offline unit tests + a reference benchmark fixture (run in CI)
qualification/   two native-arm patches rollback-arm verification checks by digest, plus one archived entry patches/MANIFEST.json catalogs
```

Full documentation map: **[`docs/INDEX.md`](docs/INDEX.md)** · Release history: **[`CHANGELOG.md`](CHANGELOG.md)**

---

## Credits and Licenses

Integrates NVIDIA Flare, the `nvidia/GLM-5.3-Flash-FP4-Local` checkpoint and chat template,
FlashInfer (`b12x` kernels) and `hyperflare-recipes`. The earlier vLLM-B12X path (vLLM and Eugene
Rakhmatulin's `spark-vllm-docker`) is credited as historical. Kit code is Apache-2.0; upstream
components and weights retain their own licenses — see [`CREDITS.md`](CREDITS.md) and
[`NOTICE`](NOTICE). No weights, native binaries, exported cores, or upstream source trees are
redistributed.
