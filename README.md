# b12x — GLM-5.3-Flash-FP4-Local on 2× NVIDIA DGX Spark

Run the full **320B MoE (18B active) `nvidia/GLM-5.3-Flash-FP4-Local`** with a **1,048,576-token
context** and **image input** on two desktop **NVIDIA DGX Spark (GB10)** boxes. One OpenAI-compatible
endpoint, built on NVIDIA's native **Flare** engine, with everything pinned, tested and automated.

## Why Use This Kit

- **A 320B model on your desk.** Two Sparks linked by a pair of QSFP cables serve the whole model
  locally. You need no datacenter GPUs and no cloud API.
- **Sees and reads.** Send text, or text with PNG, JPEG, WebP or GIF images, to the same chat API.
- **Huge working memory.** About **6.6M tokens** of GPU KV cache, enough for about six full 1M-token
  conversations behind 4 serving slots.
- **Fast.** About **41 tok/s** for a single user and **76 tok/s** in total for 4 users, with fixed
  3-token speculative decoding. Long prompts load at **2,390–2,590 tok/s**.
- **Smooth when busy.** A decode-aware prefill cap keeps streaming replies flowing while someone
  else sends a long prompt: p99 gap **485 ms**.
- **Fast resume after restarts.** A 200 GiB per node NVMe prefix cache with lossless compression
  (kept up to 7 days) means a long conversation sent again does not have to be recomputed from scratch.
- **Automated operations.** It starts on boot, and a bounded watchdog restarts an unhealthy server
  (up to 3 times in 6 hours). Strict config validation, a drift checker across both nodes, Prometheus
  alert rules and rollback to earlier builds are included.
- **Reproducible.** Every binary, model export and patch is pinned by SHA-256, and every measured
  number below comes with a receipt.

---

## Performance

Measured live on 2× DGX Spark with [`scripts/flare_bench.py`](scripts/flare_bench.py) (3 repetitions,
200-token chat replies, temperature 1.0, top-p 0.95, 4 slots; MTP-3 = fixed 3-token speculative
decoding). Tables show medians of the 3 runs. Total tok/s is all reply tokens divided by the batch
wall time, including time to first token; per request counts only the streaming part after the first
token, so it can be higher than the total at one request
([receipts](receipts/flare-vision-075-20261217/README.md)).

**Decode**

| Concurrent requests | Total tok/s (prose / code) | Per request (prose / code) | Mean accepted length (MTP-3) |
|---|---:|---:|---:|
| 1 | **40.3 / 40.9** | 42.9 / 43.6 | 2.76 / 2.83 |
| 2 | **50.9 / 55.4** | 27.4 / 31.4 | 2.72 / 2.94 |
| 4 | **74.4 / 77.5** | 21.1 / 21.9 | 2.75 / 2.90 |
| 8 *(queued behind 4 slots)* | **75.0 / 75.9** | 20.3 / 20.4 | 2.76 / 2.88 |

**Cold prefill**, total tok/s across the batch (unique prompts, no cache hits; all prompt tokens ÷ slowest
time to first token)

| Prompt length | 1 request | 2 | 4 | 8 *(4 slots)* |
|---|---:|---:|---:|---:|
| 8k | **2,579** | 2,594 | 2,583 | 2,387 |
| 16k | 2,578 | 2,570 | 2,465 | 2,432 |
| 32k | 2,576 | 2,469 | 2,455 | 2,453 |
| 64k | 2,451 | 2,452 | 2,467 | 2,456 |
| 128k | 2,416 | 2,433 | 2,438 | 2,417 |

**Images** (time to first token, one request at a time)

| Image | 512×512 | 1024×768 | 1920×1080 | 3840×2160 |
|---|---:|---:|---:|---:|
| Image tokens | 361 | 1,036 | 2,691 | 7,973 |
| Time to first token | **0.59 s** | **1.73 s** | **2.36 s** | **7.53 s** |

**Quality and checks:**
- **Photos:** 250 of 252 yes/no object questions on COCO128 answered correctly, 0 invalid. This is a
  smoke test, not a benchmark score.
- **API contract:** 7/7 checks pass: model identity and context length, sampling range, reasoning template,
  tool round trip, structured (JSON schema) output, prefix-cache reuse, cancel and recover.

---

## Image Input

Put the image inside the chat request as a base64 `data:` URL (web links are refused). On Linux:

```bash
IMG=$(base64 -w0 photo.jpg)
curl --fail http://127.0.0.1:8001/v1/chat/completions -H 'Content-Type: application/json' -d @- <<EOF
{"model": "nvidia/GLM-5.3-Flash-FP4-Local", "max_tokens": 512,
 "messages": [{"role": "user", "content": [
   {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,$IMG"}},
   {"type": "text", "text": "What is in this picture?"}]}]}
EOF
```

| Limit | Value |
|---|---|
| Formats | PNG, JPEG, still WebP and GIF (animated ones are refused); several images per request |
| Per image | up to 32 MiB and 67 megapixels (bigger files are refused). Within that, large images are shrunk to at most 8,192 image tokens |
| Refused | `http(s)://` links, broken data, a bare image token (HTTP 400); an oversized request (HTTP 413) |
| Processing | one image at a time; other images wait their turn |

**Tip:** while the server reads a 4K image, other users' replies can pause for up to about 3.6 s
(about 1.7 s at 1024×768). For busy multi-user setups, downscale photos to 1080p or less first.

---

## Why `nvidia/GLM-5.3-Flash-FP4-Local`?

- **Quantization-aware distillation, not naive rounding.** Trained with Model Optimizer
  (`modelopt v0.47.0`, FP4 QAD 1.0) against a BF16 teacher. MoE experts are in NVFP4, with routers,
  shared experts, dense MLPs and norms adapted to compensate, and attention and dense paths in FP8/MXFP8.
- **Published near-lossless accuracy.** GPQA Diamond 92.1% → **91.3%**, ToolEvalBench
  91.9% → **92.4%** vs BF16, validated specifically for 2× DGX Spark 128 GB.
- **Engineered for two Sparks.** Exported context-parallel and row-sharded, the weights take about
  **85 GiB per node**, leaving the rest of each 121 GiB box for the KV cache.

---

## Pinned Stack

| Component | Pin / Value |
|---|---|
| Hardware | 2× NVIDIA DGX Spark (GB10 / SM121, 121 GiB unified memory each), dual-rail ConnectX-7 QSFP RoCEv2 (MTU 9000) |
| OS / Driver / Kernel | DGX OS 7.6.0 (Ubuntu 24.04 aarch64), driver `580.178.04`, kernel `7.0.0-1025-nvidia` *(avoid `610.43.02` / `7.0.0-1019-nvidia`)* |
| Checkpoint | `nvidia/GLM-5.3-Flash-FP4-Local` @ `76348ddb2be2e35e39ecfc00e75dc07703f4f3d5` (~166 GiB) |
| Native Flare binary | `flare@a0df39ba` (v0.7.5-2) + [`patches/stack-075/flare-mixed-prefill-cap.patch`](patches/stack-075/flare-mixed-prefill-cap.patch) → arm `1b719af9`, `binary_sha256: 97a29f2f...` |
| Export toolchain | `hyperflare-recipes@ba577682`, `flashinfer@2a609f33`, the [`patches/stack-075/`](patches/stack-075/) export fixes, `B12X_W4A16_A4_PREFILL=1` |
| Exported core | `cdcf8001` (`--context-parallel --row-shard-prefill --row-shard-attention`, `--image-concurrency 1`) |
| Serving contract | TP2 · 4 slots · fixed MTP-3 (`--no-mtp-adaptive-verification`) · chunk `4096` · `balanced` · mixed prefill cap `512` · `-4G` reserve |
| Prefix cache | 200 GiB/node NVMe (`--prefix-cache-memory 0`, `--prefix-cache-max-age 168h`, `--lossless-kv-compression cpu`) |
| API endpoints | Head loopback `http://127.0.0.1:8001/v1` · Tailscale proxy `http://<tailnet-ip>:8000/v1` |
| Sampling / reasoning | `temperature=1.0`, `top_p=0.95`, omitted `reasoning_effort` → `Max` (`low`/`high`/`max` supported) |

---

## Quick-Start Deployment Guide (Fresh 2× DGX Spark Cluster)

The steps below build the text-only configuration (Flare `571a4471` + cap patch, core exported with
`hyperflare-recipes@339ca580`). For image input, build and export with the v0.7.5 stack above. The
scripts used to do that on this cluster are kept as a reference: the [build kit](receipts/flare-vision-075-20261217/window-kit/) and
the [switch kit](receipts/flare-vision-075-20261217/deploy-kit/). They upgrade an existing text-only cluster; they are not a
fresh-install script.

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

The text-only build uses arm `f754cd21`: upstream `flare@571a44712a281dd2b523585ad57a8811405d063d` with the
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

On a build exported with image input, see [Image Input](#image-input) to send images. Omit `reasoning_effort` for the checkpoint's **Max** default (`low` / `high` / `max` are also supported).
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
- **Rollback:** earlier Flare arms and exported cores stay on the Sparks and can be switched back by
  pin ([`docs/02-runbook.md`](docs/02-runbook.md)). Never run two owners at the same time.

---

## Repository Layout

```text
recipes/         pinned model/toolchain recipe (flare-glm53.json) & production decision records
patches/         surgical upstream patches + SHA-256 MANIFEST.json
scripts/         Flare rank runner, production owner, strict config parser, watchdog, drift checker, benchmarks
systemd/         reboot-persistent owner, watchdog and tailscale proxy
monitoring/      Prometheus alert rules (flare-alerts.yml)
receipts/        measurement receipts behind the numbers above, plus build and switch kits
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
