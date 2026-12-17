"""Usage: recipe.py text|vision. Writes the window export recipe and, once, the V-arm ledger block (capped a0df39ba)."""
import datetime, hashlib, json, os, sys
from pathlib import Path
sys.path.insert(0, "scripts")
from flare_candidate import load_recipe
from flare_refresh_stack import RELEASES, validate_recipe
from flare_run import serving_recipe

variant = sys.argv[1]
assert variant in ("text", "vision")
d = Path("local/vision-075-20261217")
rev = "a0df39ba0943e6fa75072600f3da433b0c1167f5"
varm = json.loads((d / "capped/artifact.json").read_bytes())["arm"]
manifest = json.loads(Path("native", varm, "manifest.json").read_bytes())
assert manifest["flare_binary_revision"] == rev and manifest["supports_mixed_prefill_cap"] is True
recipe = json.loads((d / "before/recipes/flare-glm53.json").read_bytes())
assert recipe["flare_revision"].startswith("571a4471") and recipe["vision"] is False
assert "image_concurrency" not in recipe
for name, value in RELEASES[rev]["revisions"].items():
    recipe[name.replace("-", "_") + "_revision"] = value
if variant == "vision":
    recipe["vision"] = True
    recipe["image_concurrency"] = 1
validate_recipe(recipe)


def save(path, data):
    tmp = path.with_name(path.name + f".stage-{os.getpid()}")
    with tmp.open("xb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


target = Path("recipes/flare-glm53.json")
save(target, (json.dumps(recipe, indent=2) + "\n").encode())
loaded = load_recipe(target)
ledger = Path(".env")
if serving_recipe(loaded).get("native_arm") != varm:
    before = (d / "before/.env").read_bytes()
    assert ledger.read_bytes() == before
    block = f"""
# --- vision-075-20261217 window 1 exports {datetime.datetime.now(datetime.timezone.utc).isoformat()} ---
# Independent variable: export the text and vision cores on toolchain stack-075 (Flare a0df39ba, recipes ba577682,
# FlashInfer 2a609f33). Exports only; production C is restored after the window, no adoption.
# Frozen: checkpoint 76348ddb, TP2 CP row-shard, slots4, MTP3, chunk4096, native dense, reserve4, cap 512.
# Gate: receipts/flare-vision-075-20261217/gate.txt. Rollback: FLARE_NATIVE_ARM={"f754cd21a98d110ef0fac06e5957938acb2eb5a0ad14653747652c588a21b551"} with cap 512.
FLARE_NATIVE_ARM={varm}
FLARE_SCHEDULER_MIXED_PREFILL_MAX_TOKENS=512
""".encode()
    with ledger.open("ab") as f:
        f.write(block)
        f.flush()
        os.fsync(f.fileno())
served = serving_recipe(load_recipe(target))
assert served["native_arm"] == varm and served.get("scheduler_mixed_prefill_max_tokens") == 512
print(json.dumps({"variant": variant, "recipe_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
                  "vision": served.get("vision"), "image_concurrency": served.get("image_concurrency")}))
