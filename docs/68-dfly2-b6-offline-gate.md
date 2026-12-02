# DFly2-B6 Offline Feasibility & Memory Gate (`AngelSlim/GLM-5.3-Flash-DFly2-B6`)

Evaluates the Step 1 offline feasibility gate for adopting `AngelSlim/GLM-5.3-Flash-DFly2-B6` as a zero-KV-overhead block-parallel speculative drafter for `nvidia/GLM-5.3-Flash-FP4-Local@76348ddb` on our 2× DGX Spark (GB10 / SM121, 121 GiB unified RAM per node, TP2 + CP).

**Verdict (2026-12-02):** **PARKED — BLOCKED UPSTREAM (DO NOT PROTOTYPE YET).** The license and architecture are compatible, and replacing built-in MTP layer 45 + the 12th KV page layer reclaims `2.003 GiB/rank` of weights plus `+9.09%` (`12/11`) per-token KV efficiency. However, the published drafter ships `18.00 GiB` of unquantized BF16 MoE routed experts (`93.4%` of its `19.263 GiB` total), so **neither BF16 (`−28.8%` net KV) nor online MXFP8 (`−5.6%` net KV) meets our KV-neutrality gate on 121 GiB GB10**. Meeting the gate requires **NVFP4/MXFP4 expert quantization** (which yields **`+4.3%` net KV**, `~7.02M` tokens) plus an upstream `glm53` NoPE-MLA + 2,048-pick DCP DFly2 recipe in `hyperflare-recipes`.

---

## 1. Published Checkpoint & Metadata Audit

Verified directly from `AngelSlim/GLM-5.3-Flash-DFly2-B6` (`config.json`, `model.safetensors.index.json`, Hugging Face API):

| Property | Observed Value |
|---|---|
| Repository / License / Gated | `AngelSlim/GLM-5.3-Flash-DFly2-B6` · `apache-2.0` · ungated (`gated: false`) |
| Architecture | `DFlyGlm53DraftModel` (`glm5_next_text`, `mla_use_nope: true`, `qk_rope_head_dim: 0`, `mhc: true`) |
| Layers & MoE | `3` sparse MoE layers × `128` routed experts (`top-3`, `moe_intermediate_size: 2048`, `hidden_size: 4096`) + `1` shared expert/layer |
| Paired target layers | `[35, 39, 43]` (KV sharing + top-2,048 sparse-indexer sharing; `index_kpool: 4`, `index_kpool_compress: true`) |
| Block / conditioning | `block_size: 6` (anchor + 5 draft tokens), `mask_token_id: 154821`, `mtp_fusion: "slot0"`, `hidden_correction.attentive` (`gated`, `hidden_embed`) |
| Embedding / LM head | Shared with target (not stored in drafter repo) |
| Total checkpoint size | **`20,683,282,696 B` (`19.263 GiB`)**, `1,233` BF16 tensors (`~10.34B` params) |
| Routed MoE expert share | `1,152` tensors (`3 × 128 × {gate, up, down}` × `4096 × 2048` BF16) = **`18.000 GiB` (`93.4%` of drafter)** |
| Dense + correction + fusion | `81` tensors (`self_attn`, `shared_experts`, `hidden_correction`, `mtp_fusion`, norms) = **`1.263 GiB` (`6.6%`)** |
| Existing HF quantizations | Only 2 GGUF conversions (`mxxm-t/GLM-5.3-Flash-DFly2-GGUF`, `jucee/GLM-5.3-Flash-DFly2`); **0 NVFP4/MXFP4 safetensors checkpoints** |

---

## 2. Exact TP2 Unified-Memory & KV Pool Delta (GB10, 121 GiB/Node)

Baseline reference: adopted §6 context-parallel core `06963cac` (`gb10-tp2-202612020214`, `page_tokens=512`, `6.73–6.88M` physical GPU KV tokens, `~23.0 GiB/rank` KV pool across 12 page layers = 11 target DSA layers + 1 MTP layer).

- **Reclaimed by `--no-mtp` (verified from `GLM-5.3-Flash-FP4-Local@76348ddb` safetensors headers):**
  - Layer 45 weights (`2,628` tensors across shards 1–2): **`4.302 GB` (`4.006 GiB`) total → `2.003 GiB/rank` TP2**.
  - 12th KV page layer eliminated (`12 → 11` page layers): **`12/11 = +9.09%`** more KV tokens per GiB of KV RAM.

| DFly2-B6 Weight Precision | Est. Drafter Weight / Rank (TP2) | Net RAM Delta vs MTP-45 (`+2.00 GiB`) | Resulting KV RAM / Rank (from `23.0 GiB`) | Effective KV Tokens (incl. `12/11` layer gain) | Step-1 KV Gate (`≥ 6.73M`) |
|---|---:|---:|---:|---:|---|
| **BF16 (published)** | `~10.00 GiB` (`9.63` sharded + `~0.37` repl.) | `−8.00 GiB` | `~15.0 GiB` | `~4.79M` (**−28.8%**) | **FAIL** |
| **Online MXFP8** (`~1.03 B/param`) | `~5.10 GiB` | `−3.10 GiB` | `~19.9 GiB` | `~6.35M` (**−5.6%**) | **FAIL** |
| **NVFP4/MXFP4 experts + MXFP8 dense** | `~3.03 GiB` (`2.53` routed + `0.50` dense) | `−1.00 GiB` | `~22.0 GiB` | **`~7.02M` (+4.3%)** | **PASS** |

---

## 3. Upstream Stack Blockers Verified in Source

1. **No online BF16→NVFP4/MXFP4 MoE expert quantizer in `hyperflare-recipes@339ca580`:** `hyperflare_recipes/recipes/deepseek41/dfly2_weights.py` only supports `draft_body_quantization in (None, "mxfp8")` for dense projections and expects pre-quantized MXFP4 routed experts (`loader.load_mxfp4_experts`). Quantizing `AngelSlim/GLM-5.3-Flash-DFly2-B6`'s 18 GiB BF16 experts to NVFP4-CSF or MXFP4 requires an offline calibrated quantization pass (e.g., ModelOpt / AutoRound) and accuracy verification of acceptance length against `GLM-5.3-Flash-FP4-Local` hidden states.
2. **No `glm53/dfly2.py` recipe component:** `deepseek41/dfly2.py` is tied to DeepSeek-V4.1's compressed RoPE MLA + 512-pick indexer, whereas `glm53` uses NoPE-MLA (`qk_rope_head_dim=0`), 2,048-pick `index_kpool_compress=true`, and DCP 512-token sharded KV pages across TP2 RoCE.
3. **Related upstream watch item:** `hyperflare-recipes#6` (`brandonmmusic-max`) explores `incoai/GLM-5.3-Flash-DFlash2` on SM120 PCIe (not yet qualified on SM121 GB10 or stock FP4-Local checkpoints).

## 4. Re-Entry Criteria

Re-open DFly2-B6 on this cluster only when **both** hold:
1. A verified **NVFP4-CSF or MXFP4** safetensors quantization of `AngelSlim/GLM-5.3-Flash-DFly2-B6` (`≤ 3.2 GiB/rank` at TP2) is available and retains mean acceptance length `≥ 3.5` against `nvidia/GLM-5.3-Flash-FP4-Local@76348ddb`.
2. Upstream `local-inference-lab/hyperflare-recipes` lands native `glm53` DFly2 support (NoPE-MLA + 2,048-pick index sharing + DCP TP2 RoCE).
