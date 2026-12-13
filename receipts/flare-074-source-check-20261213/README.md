# Export dependency review on 2026-12-13

The [source receipt](sources.json) comes from three independent full checkouts.
Each commit was verified with `git merge-base --is-ancestor`. In order these
cover Flare #708, #683 and #689, recipes #300 and #131, and FlashInfer #318
and #357. The pin and verify commands produced identical results. The
[export lock](../../recipes/flare-074/uv.lock) resolves 105 packages across
targets. A locked Linux ARM64 dry run on the full trees selected 97 packages
for Python 3.12 with the test extra.

Both Sparks also read a metadata-only copy under
`local/vision-074-20261213/metadata/fixture/` and ran
`uv sync --dry-run --frozen --offline --extra test --python /usr/bin/python3`.
The head used uv 0.12.6 and the worker used 0.11.30. Both used Python 3.12.3,
selected 97 packages and reported 34 downloads needed. Neither created a
virtual environment. The two `plan.txt` package lists had the same digest.

```sh
grep '^ +' plan.txt | LC_ALL=C sort | sha256sum
# 9f829c2b5c97bdf32ab1d9dda762f30dd83195b7cd72f2e3713d0737c300ef59
```

Both selected PyTorch 2.14.1+cu132, torchvision 0.29.1+cu132, cuBLAS
13.11.0.59 and local paths for the four export packages. The frozen dry run
reads the lock without checking project freshness. The full on-node
`--locked` sync, native build, dual-HCA compile, actual imports and export
tests remain open. The incumbent stayed on the original stack throughout.
