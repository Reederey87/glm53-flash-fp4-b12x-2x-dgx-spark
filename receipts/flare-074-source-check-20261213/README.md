# Export dependency review on 2026-12-13

## Current candidate with Pillow 13

[New source receipt](sources-pillow13.json) for the shared text and image
preparation environment. The reviewed pins and ancestor checks are unchanged.
The ignition project requires Pillow 13.0.0 in place of its upstream 12.3.0
pin for the [Pillow security fixes](https://pillow.readthedocs.io/en/stable/releasenotes/13.0.0.html#security).
Only the ignition requirement and the Pillow package changed in the export
lock. The pin and verification digests matched on fresh full checkouts.
The locked Linux ARM64 dry run selected 97 packages.

Both Sparks ran a frozen dependency dry run in
`local/vision-074-20261213/pillow-1da3796/metadata/`. Each plan included
97 packages and indicated 35 downloads before the isolated test. The only
registry version change from the earlier plan was Pillow. The sorted
`plan.txt` package lines on both machines hashed to
`8d4d5ce5792503b12316a34850fcd1d4662c3c5f8e0839e47d82e7d890c4831b`.

A separate `kit/.venv` on each Spark installed only the ARM64 Pillow 13.0.0
wheel. All 18 focused tests passed on each host, including static JPEG,
PNG, WebP and GIF fixtures. No production packages changed. A full export
environment sync, native qualification and live image checks remain pending.

## Earlier dependency dry run before the Pillow correction

The [source receipt](sources.json) comes from three independent full checkouts.
Each commit was verified with `git merge-base --is-ancestor`. In order these
cover Flare #708, #683 and #689, recipes #300 and #131, and FlashInfer #318
and #357. The pin and verify commands produced identical results. The
original export lock resolved 105 packages across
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

## Pinned checkpoint metadata

Both Sparks tested the refreshed preflight from `e9e081a` against the installed
[NVIDIA snapshot](https://huggingface.co/nvidia/GLM-5.3-Flash-FP4-Local/tree/76348ddb2be2e35e39ecfc00e75dc07703f4f3d5).
The 35,266,806-byte [index](https://huggingface.co/nvidia/GLM-5.3-Flash-FP4-Local/blob/76348ddb2be2e35e39ecfc00e75dc07703f4f3d5/model.safetensors.index.json)
matched the Hub's linked SHA-256
`1981941b2fabb9271ae3a3cb76be6ea41927f730b6633471d3c147106703aeea`
before JSON parsing. Both ranks resolved 295,041 entries to 42 distinct files
totalling 177,463,841,024 bytes. The head used the shared blob store and the
worker used repository-local blobs. Both passed seven focused tests.
Logs are in `local/vision-074-20261213/check-index-e9e081a/check.log` per rank.

This check covers index identity, file locations and existence. It does not
hash every weight shard. Keep the native weight verification enabled.
[GHSA-4j2p-28q2-5m79](https://github.com/advisories/GHSA-4j2p-28q2-5m79)
remains open for the preparation dependency Accelerate 1.14.0. No patched
release was listed on 2026-12-13. Use only the pinned snapshot in this
environment. This validation does not patch the dependency.
