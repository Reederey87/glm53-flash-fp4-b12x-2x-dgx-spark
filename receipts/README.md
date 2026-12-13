# Current Production Receipts (2026-12-02 Release)

The [unprivileged startup repeat](flare-idle-worker-20261213/README.md) passed on December 13 with 6,990,336 KV tokens.

See the [warm-restart experiment](flare-warm-restart-20261211/README.md) for the rejected startup change. Earlier
qualification runs and superseded A/B arms remain in git history and are summarized
in [`docs/INDEX.md`](../docs/INDEX.md) and [`CHANGELOG.md`](../CHANGELOG.md).

## Active Deployment Identity

- **Model:** `nvidia/GLM-5.3-Flash-FP4-Local` (`76348ddb2be2e35e39ecfc00e75dc07703f4f3d5`)
- **Native Binary Arm:** `f754cd21a98d110ef0fac06e5957938acb2eb5a0ad14653747652c588a21b551`
  (`flare@571a4471` + [`patches/flare-mixed-prefill-cap.patch`](../patches/flare-mixed-prefill-cap.patch), `binary_sha256: 9589d250...`)
- **Exported Core:** `613673456e58fdcb356ff23a6b6374f2cdefea1acae21f167497427a27973aae`
  (`gb10-tp2-202612020406`, `--context-parallel --row-shard-prefill --row-shard-attention`,
  `hyperflare-recipes@339ca580`, `flashinfer@e34540cc7`, `B12X_W4A16_A4_PREFILL=1`)
- **Serving Config:** `balanced` scheduler, `--scheduler-mixed-prefill-max-tokens 512`,
  TP2 / 4 slots / MTP-3 (`--no-mtp-adaptive-verification`), `-4G` reserve,
  200 GiB/rank NVMe prefix cache (`--prefix-cache-memory 0`, `168h` TTL, `--lossless-kv-compression cpu`)

## Receipt Index

- [2026-12-13 incumbent text smoke](flare-vision-text-control-20261213/README.md) before the image window.

| Directory | What it verifies |
|---|---|
| [`flare-s10-mixed-20261202/`](flare-s10-mixed-20261202/) | Active binary arm `f754cd21`: 3-way mixed-load A/B (`off` vs `1024` vs `512` — **−59% p99 ITL**, **−73% max ITL**), pure decode (`44.32 / 86.33 / 162.08 / 160.16 tok/s`), pure cold prefill (`8k–128k`), and 7/7 API smoke (`api-smoke-cap512.json`). |
| [`flare-s9-rowshard-20261202/`](flare-s9-rowshard-20261202/) | Active core `61367345`: 2× cold boots (`7,180,800` / `6,902,784` GPU KV tokens), full `8k–128k × c1–c8` cold prefill speed smoke (`2,353–2,538 tok/s`), **980k cold exact retrieval in `466.44 s` (`2,100 tok/s`)**, 100-item public generation (`44/50` @ 64t, `49/50` @ 1024t), multi-turn agent cohort (`99.05%` cache hit, `0.210 s` TTFT, `92.1 ms` p99 ITL), constrained JSON decoding, and decode bench. |
| [`flare-s2b-compression-20261201/cpu/`](flare-s2b-compression-20261201/cpu/) | Active 200 GiB/rank NVMe prefix cache + CPU ZKV1 lossless KV compression (`−31.34%` disk footprint → ~291 GiB raw equivalent, `0.685 s` 128k cross-restart restore, 0 GPU VRAM overhead). |
| [`flare-s6-cp-20261201/capacity-stress-2x1m-s6-cp.jsonl`](flare-s6-cp-20261201/capacity-stress-2x1m-s6-cp.jsonl) | Simultaneous `2 × 1,000,000`-token cold concurrent admission on context-parallel TP2 with 0 preemptions and 0 OOMs. |

The [targeted file-advice comparison](flare-file-advice-20261212/README.md) records the second rejected startup experiment.

The [awake-health comparison](flare-awake-health-20261212/README.md) records the adopted native readiness and watchdog changes.

The [prefix payload experiment](flare-prefix-payload-20261212/README.md) preserves the rejected range-advice patch and the production restore replay.
