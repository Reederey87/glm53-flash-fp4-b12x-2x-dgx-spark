# GLM image export prerequisites

The binary candidate is [Flare v0.7.4](https://github.com/NVIDIA/hyperflare-inference/releases/tag/v0.7.4)
(`1204b6d1`). Verify it on the existing core first. The next export must be
text-only, with the binary and toolchain held fixed for the later image test.
These are source checks. None of the options below has a measured speed or
accuracy result on that new stack.

## Export controls

The defaults below come from the
[GLM recipe](https://github.com/local-inference-lab/hyperflare-recipes/blob/d14ddc9c90bb98e4367119d809f8cb51c58a265e/hyperflare_recipes/recipes/glm53/recipe.py),
[shared recipe options](https://github.com/local-inference-lab/hyperflare-recipes/blob/d14ddc9c90bb98e4367119d809f8cb51c58a265e/hyperflare_recipes/parameters.py)
and [ignition options](https://github.com/NVIDIA/hyperflare-inference/blob/v0.7.4/ignition/parameters.py).
Risk estimates are assumptions. Recheck the options against the final pins.

| Option | Declared for GLM | Upstream default | Effect and risk | New export | Evidence |
| --- | --- | --- | --- | --- | --- |
| `--max-concurrency`, `--prefill-chunk-size` | Yes | 32, 4096 | Graph capacity affects memory. Keep 4 and 4096. | Yes for catalog changes | Verified |
| `--no-context-parallel` | Yes | CP enabled | Disabling it changes KV distribution. Keep CP. | Yes | Verified |
| `--row-shard-prefill`, `--row-shard-attention` | Yes | Both off | Shard rows and gather attention weights. Attention requires row sharding. Keep both on. | Yes | Verified |
| `--native-dense-activations` | Yes | Off | Native quantized dense activations need calibration. Keep enabled and use explicit A16 for the W4A16 tower projections. | Yes | Verified |
| `--language-model-only`, `--image-concurrency` | Yes | Vision on, min(4, slots) | Mutually exclusive. First export text only, then one image slot. Tower memory reduces KV capacity. | Yes | Verified |
| `--mtp-draft-tokens`, `--no-mtp-adaptive-verification` | Yes | 5, adaptive | Captures verification widths. Retain fixed 3. | Yes for the catalog | Verified |
| `--mtp-only` | No | MTP only with learned drafts | Obsolete spelling. | N/A | Verified |
| `--include-no-mtp` | Yes | Off | Adds graphs for serving with MTP disabled. Extra capture memory. | Yes | Verified |
| `--draft-head-quantization nvfp4` | Yes | Checkpoint precision | Separate draft vocabulary projection can change acceptance and memory. Defer. | Yes | Verified |
| `--draft-projection-quantization nvfp4` | Yes | Checkpoint precision | Changes draft eh_proj and attention o_proj. Test separately. | Yes | Verified |
| `--draft-body-quantization`, `--markov-head-quantization` | No usable choices | Unset | Shared definitions lack GLM choices. | N/A | Verified |
| `--packed-prefill`, `--vocabulary-parallel-sampling`, `--mla-compute-mode`, `--force-moe-decode-a16`, `--shard-hyperconnections`, `--expert-scale-compression` | No | N/A | Other recipes' flags cannot select these paths here. | N/A | Verified |
| `--speculative-graph-budget` | Ignition only | Unset | Requires packed target verification, disabled for this recipe. | N/A | Verified |
| `--reuse-weights` | Ignition export | Off | References existing payloads. Avoid introducing a dependency on rollback files. | Yes | Verified |
| `--autotune-effort audit` | Yes | default | Changes tuning search and preparation time. No automatic clock lock. | Yes | Verified |
| `--lock-gpu-clocks` | Yes | Off | Requests a graphics clock lock during tuning. Keep off. | Yes to retune | Verified |
| `--enable-offload` | Yes | Off | Adds tiered routed-expert storage. Host RAM shares the GB10 memory pool. | Yes | Verified |
| `B12X_W4A16_A4_PREFILL_FUSED_SUM=1` | FlashInfer environment | 0 | Atomic scatter-add may change reduction order. Leave unset. | Yes | Verified |

At [FlashInfer 068de258d](https://github.com/local-inference-lab/flashinfer/commit/068de258d189fce487505cdfe032e6ab9f052d1c)
the route synchronization fix `314f72d4f` and verification barrier `9073e670f`
are present. Recipes `d14ddc9c` includes the memory fix `063508a1` and image
specifications `50080ae3`. Recheck dual-HCA compile cache identity, actual
loaded dependencies and the tuner's CSF choices before qualifying the export.

## Binary and continuation checks

The cap patch leaves pure prefills unchanged. During decode it limits the
ordinary, scored and terminal catalogs used by selection and discovery, and
filters packed shapes by total packed tokens. It retains the smallest solo
graph if the core has no smaller one. It forces feedback before another
prefill under balanced and throughput policies. GLM image prefill has no
atomic spans. The separate vision graph remains outside the cap.

On 2026-12-13, both ranks of the accepted `61367345` core reported ABI 14
and 2,632 device counter bytes in the signed rank bodies. Both Sparks passed
the five CPU tests in `tests/components/test_vision_state.py` from Flare
`1204b6d1`, using the existing Python environment. Both source trees included
`452c3686`, `0fca9938` and `9cd0cfad`. Repeat with the frozen export
environment. Follow the [qualification runbook](02-runbook.md#image-input-qualification).
