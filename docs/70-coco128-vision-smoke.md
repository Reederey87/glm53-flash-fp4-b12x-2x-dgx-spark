# COCO128 image smoke

Use this local quality check on the isolated, vision-enabled candidate after
checking its binary, signed core, memory guard and model card. It exercises
the same loopback chat endpoint as the [image matrix](02-runbook.md#image-smoke-on-the-isolated-candidate).
Keep other clients out. Stop load below 1.5 GiB MemFree on either node.

[Ultralytics COCO128](https://docs.ultralytics.com/datasets/detect/coco128)
uses COCO train2017 images and reuses the same split for validation.
The [class map](https://github.com/ultralytics/ultralytics/blob/main/ultralytics/cfg/datasets/coco128.yaml)
defines 80 classes. This archive contains 71 represented classes. It has
128 JPEGs and 128 label files but only 126 matching IDs. Images 250 and 508
have no matching labels. Labels 656 and 659 have no matching images.

Download once into the ignored local directory. The offline command checks the
archive size and SHA-256, decodes every JPEG, validates the boxes, and pairs
questions without contacting a server.

```bash
mkdir -p local/coco
curl --fail --location --proto '=https' --proto-redir '=https' \
  https://github.com/ultralytics/assets/releases/download/v0.0.0/coco128.zip \
  -o local/coco/coco128.zip
uv run --locked --group vision python scripts/flare_vision_coco.py local/coco/coco128.zip
```

For the live run, use the isolated kit on the head and a fresh output path.
The script never sends an image to a remote URL.

```bash
uv run --locked --offline --group vision python scripts/flare_vision_coco.py \
  local/coco/coco128.zip --out local/coco/vision-01
```

- Generate one caption per JPEG. Require 128 complete responses with image
  tokens. Read the captions beside the images for semantic review. Keep the
  archive and captions local. Box labels provide no reference captions.
- The [checkpoint template](https://huggingface.co/nvidia/GLM-5.3-Flash-FP4-Local/blob/76348ddb2be2e35e39ecfc00e75dc07703f4f3d5/chat_template.jinja)
  opens reasoning even with `enable_thinking=false`. Keep the default Max effort
  and set [request budgets](https://github.com/NVIDIA/hyperflare-inference/blob/v0.7.4/docs/api.md#L514-L523).
  Captions allow 96 reasoning tokens within 192 total. Object questions allow
  24 within 48. The forced close counts toward the total. Check the recorded
  reasoning counts. Only complete final answers earn credit. A truncated
  yes/no answer is invalid even when the visible prefix looks correct.
  Both clients request temperature 0.95, the incumbent's advertised minimum.
  It clamps requests for zero to that minimum. Seed 1234 fixes the input
  sampling parameter but cannot guarantee identical answers across launches.
- Ask one positive and one negative yes/no question for each matched image.
  Use the largest box by normalized area as the positive. Match each positive
  class once to another image without that class annotated. This balances
  the exact question frequencies across both answers. Treat missing objects
  as annotation-based negatives, which can include labeling omissions.
- The proposed local smoke threshold is at least 114/126 correct in each
  direction (90% rounded up) and zero invalid answers. Review misses before
  promotion. The summary covers object presence and successful caption
  generation. It cannot establish bounding-box AP or semantic caption quality.
  This is a small diagnostic inspired by [object polling](https://aclanthology.org/2023.emnlp-main.20/).
  No published benchmark equivalence or generalization claim follows.
