# Receipts

This folder keeps only the receipts that open work still depends on. Each one is a
measurement record, not upstream code.

| Directory | Why it is kept |
|---|---|
| [`flare-074-source-check-20261213/`](flare-074-source-check-20261213/README.md) | Source pins and lock (`e691a420`) for the Flare v0.7.4 export stack (`upstream/stack-074`), used by the v0.7.4 export and binary qualification and the vision evaluation. |
| [`flare-074-abba-20261214/`](flare-074-abba-20261214/README.md) | Rejection of the stock v0.7.4 binary on cold 8k prefill, and `verification.json`, the build receipt for native arm P (`6e5067a9`) that the vision evaluation serves. |
| [`flare-vision-eval-20261215/`](flare-vision-eval-20261215/README.md) | The vision impact evaluation (text cost, image function, 4K interference) that a later capped vision arm compares against. Not adopted. |
| [`flare-vision-075-20261217/`](flare-vision-075-20261217/README.md) | The vision release now in production (owner decision; gate not passed): build window, deploy, live speed and image receipts, COCO128, and the operator kits including the rollback to the text release. |

## Production identity

- Model `nvidia/GLM-5.3-Flash-FP4-Local` @ `76348ddb2be2e35e39ecfc00e75dc07703f4f3d5`.
- Since 2026-12-17: native arm `1b719af9` (`flare@a0df39ba` v0.7.5-2 + [`patches/stack-075/flare-mixed-prefill-cap.patch`](../patches/stack-075/flare-mixed-prefill-cap.patch), binary `97a29f2f…`).
- Exported vision core `cdcf8001` (`gb10-tp2-202612171726`, `--context-parallel --row-shard-prefill --row-shard-attention`, `--image-concurrency 1`, `hyperflare-recipes@ba577682`, `flashinfer@2a609f33`, stack-075 export fixes, `B12X_W4A16_A4_PREFILL=1`). Decision: [`flare-production-decision-20261217.json`](../recipes/flare-production-decision-20261217.json).
- Rollback, the text release: arm `f754cd21` (`flare@571a4471` + [`patches/flare-mixed-prefill-cap.patch`](../patches/flare-mixed-prefill-cap.patch), binary `9589d250…`) with core `61367345` (`gb10-tp2-202612020406`, `hyperflare-recipes@339ca580`, `flashinfer@e34540cc7`).
- Serving (both): `balanced`, mixed-prefill cap 512, TP2, 4 slots, fixed MTP-3, `-4G` reserve, 200 GiB/rank NVMe prefix cache with CPU lossless KV compression and a 168 h TTL.

## Archived receipts

The December 2 release receipts (S2B compression, S6 context parallel, S9 row
sharding, S10 mixed-prefill cap) and the December 11–15 startup, prefix and capacity
windows were removed on 2026-12-16. They remain at the
[`archive/pre-housekeeping-20261216`](https://github.com/Reederey87/glm53-flash-fp4-b12x-2x-dgx-spark/tree/archive/pre-housekeeping-20261216/receipts)
tag. The README links each headline number to its archived file, and
[`docs/INDEX.md`](../docs/INDEX.md) maps the explanations.
