# Credits

This kit is largely an integration. Almost everything that does heavy work was
written by someone else; the sections below say exactly who, under which terms,
and how this repository uses it. If a statement here and an upstream license
disagree, the upstream license wins.

The kit itself (scripts, systemd units, recipe, documentation) is
**Apache-2.0**, copyright 2026 Reederey87 — see [LICENSE](LICENSE) and
[NOTICE](NOTICE).

## What this repository does *not* redistribute

- Model weights (`nvidia/GLM-5.3-Flash-FP4-Local`, ~166 GiB).
- Native Flare binaries and exported cores (built and exported on the Sparks).
- Upstream source trees (Flare, `flashinfer`, `hyperflare-recipes`).

Weights are staged on the target hosts by the operator; Flare, FlashInfer and
`hyperflare-recipes` are checked out at pinned revisions on the Sparks. Receipts are
measurements, not distributions of upstream code.

## Engines and kernels

| Work | Author / project | License | How this kit uses it |
|---|---|---|---|
| [FlashInfer](https://github.com/flashinfer-ai/flashinfer) | FlashInfer project | Apache-2.0 | Kernel layer of the Flare export toolchain, including the `b12x` package under `flashinfer/experimental/b12x`. Pinned per recipe; some export fixes are applied as digest-checked patches from `patches/`. |
| [b12x](https://github.com/local-inference-lab/b12x) | local-inference-lab contributors | Apache-2.0 | SM120/SM121 kernel library: NVFP4/MXFP8 GEMM, fused MoE, sparse/compressed MLA, RoCEnante collectives (`comm.roce`). Now vendored in FlashInfer; this kit runs that copy rather than a separate package. |

## Model and prompt format

| Work | Author | License | How this kit uses it |
|---|---|---|---|
| [`nvidia/GLM-5.3-Flash-FP4-Local`](https://huggingface.co/nvidia/GLM-5.3-Flash-FP4-Local) | NVIDIA Corporation | [NVIDIA Open Model Agreement](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-open-model-agreement/) | The served checkpoint and its chat template. `recipes/flare-glm53.json` serves this checkpoint revision; the reasoning-default contract (omitted effort = Max) follows the checkpoint template. Weights are downloaded by the operator, never included here. |
| [GLM-5.3-Flash](https://huggingface.co/zai-org/GLM-5.3-Flash) | Z.ai / Zhipu AI | MIT | The base model the checkpoint quantizes. |
| Model Optimizer (QAD) | NVIDIA | Apache-2.0 | Produced the checkpoint's quantization; cited in the model card, not run by this kit. |

## Native Flare integration

| Work | Author | License | How this kit uses it |
|---|---|---|---|
| [NVIDIA Flare (`flare-local-inference`)](https://github.com/NVIDIA/flare-local-inference) | NVIDIA Corporation | Apache-2.0 | Production uses a pinned Flare checkout and compiled native artifact on the Sparks. This kit supplies launch/supervision, source patches and numerical/performance qualification fixtures; upstream source trees and binaries are not vendored. The selected native manifest and exact source revision are recorded in the release decision and receipts. Published capacities remain separate from measured local pools. |

## Derived from the author's earlier kit

| Work | Author | License | How this kit uses it |
|---|---|---|---|
| [`Reederey87/glm53-flash-exl3-2x-dgx-spark`](https://github.com/Reederey87/glm53-flash-exl3-2x-dgx-spark) | Reederey87 | Apache-2.0 | `scripts/tailscale_proxy.py` is adapted from that kit's runtime tree, as are the unit shape (oneshot + `RemainAfterExit`, health gate, two-node memory gate) and the smoke conventions. Retargeted to the `b12x-flare-*` units and the 90 GiB `MemFree` / 100 GiB `MemAvailable` gate. |

## Measurement sources

- The serving matrix in `docs/03-gate.md` follows the workspace's speed-smoke
  procedure: cache-cold prefill at 8k/16k/32k/64k/128k, decode with speculative
  acceptance at concurrency 1/2/4/8.
- Pools, prefill and decode figures in the README are this pair's own receipts.
  Current pools are in the README Status section and
  `recipes/flare-production-decision-20261202.json`; docs/63 keeps the November
  provisional floor and pause record.

## If you reuse this kit

Keep `LICENSE`, `NOTICE` and this file. If you redistribute the weights, native
binaries or exported cores, their terms apply on top of this kit's Apache-2.0 — in particular the
NVIDIA Open Model Agreement for `nvidia/GLM-5.3-Flash-FP4-Local`.

## Historical: the vLLM-B12X path

Until November 2026 this kit served the model with [vLLM](https://github.com/vllm-project/vllm)
(Apache-2.0) in the `eugr/spark-vllm-b12x` image, orchestrated by
[eugr/spark-vllm-docker](https://github.com/eugr/spark-vllm-docker) (Eugene Rakhmatulin, MIT).
Those launch files were removed on 2026-12-16 and remain at the
[`archive/pre-housekeeping-20261216`](https://github.com/Reederey87/glm53-flash-fp4-b12x-2x-dgx-spark/tree/archive/pre-housekeeping-20261216) tag.
