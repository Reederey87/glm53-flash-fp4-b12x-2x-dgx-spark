"""Usage: verify.py RANK t|v. The live native argv, executable, arm and core are the named arm's on this rank.
t: stock v0.7.8 arm built in this window, no cap flag. v: production V, arm 1b719af9 with cap 512. Both: vision core."""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, "scripts")
import flare_run as f

rank, variant = sys.argv[1:]
assert rank in ("0", "1") and variant in ("t", "v")
e = Path("local/refresh-078-20261222")
VARM = "1b719af9bda6960f2549c278b812c46b7a842b5578f1983a261d422eb0ed9cc3"
VREV = "a0df39ba0943e6fa75072600f3da433b0c1167f5"
TREV = "4c89a8c92da7b4f54bf927141b76bcf8487c9c3d"
CORE = "cdcf80016270037c562cb6536db4c45f72633f5c66b38c6b1d581e3b6626c547"
recipe = f.serving_recipe(f.load_recipe(f.RECIPE))
arm = json.loads((e / "stock/artifact.json").read_bytes())["arm"] if variant == "t" else VARM
assert recipe["native_arm"] == arm
assert recipe.get("vision") is True and recipe.get("image_concurrency") == 1
cap = recipe.get("scheduler_mixed_prefill_max_tokens")
assert cap == (None if variant == "t" else 512), cap
root = Path(recipe["runtime_root"])
state = json.loads((root / "local/accepted-core.json").read_bytes())
assert state["core_id"] == CORE
expected = f.serving_command(recipe, int(rank), state)
pid = subprocess.check_output(["pgrep", "-u", "nvidia", "-x", "flare"], text=True).strip()
assert pid.isdigit()
proc = Path("/proc") / pid
argv = (proc / "cmdline").read_bytes().rstrip(b"\x00").decode().split("\x00")
assert argv == expected
assert (proc / "exe").resolve() == Path(expected[0])
manifest = json.loads((root / "native" / arm / "manifest.json").read_bytes())
assert manifest["flare_binary_revision"] == (TREV if variant == "t" else VREV)
if variant == "t":
    assert "patch_path" not in manifest and "supports_mixed_prefill_cap" not in manifest
    assert "--scheduler-mixed-prefill-max-tokens" not in argv
controls = {"--rank": rank, "--max-concurrency": "4", "--mtp-draft-tokens": "3", "--memory-limit": "-4G",
            "--scheduler-policy": "balanced", "--prefix-cache-memory": "0", "--lossless-kv-compression": "cpu",
            "--prefix-cache-disk-limit": "200G", "--prefix-cache-max-age": "168h"}
if variant == "v":
    controls["--scheduler-mixed-prefill-max-tokens"] = "512"
for flag, value in controls.items():
    assert argv[argv.index(flag) + 1] == value, flag
assert "--no-mtp-adaptive-verification" in argv and "--verify-weights" in argv
# The store the launcher uses is the directory rank.sh moves.
assert argv[argv.index("--prefix-cache-disk") + 1] == str(root / "prefix-cache")
print(json.dumps(dict(rank=int(rank), variant=variant, arm=arm, revision=manifest["flare_binary_revision"],
                      sha256=manifest["binary_sha256"], core=state["core_id"], controls=controls)))
