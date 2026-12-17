"""Usage: accept.py text|vision RECEIPT. Inspects the new core with the V arm and writes a candidate acceptance file under the window directory only."""
import hashlib, json, subprocess, sys
from pathlib import Path

variant, receipt_path = sys.argv[1], Path(sys.argv[2])
assert variant in ("text", "vision")
root = Path("/home/nvidia/b12x-flare")
sys.path.insert(0, str(root / "scripts"))
from flare_candidate import load_recipe
from flare_provenance import verify_export_receipt

w = root / "local/vision-075-20261217"
d = w / variant
varm = json.loads((w / "capped/artifact.json").read_bytes())["arm"]
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
receipt = json.loads(receipt_path.read_bytes())
plan, argv = receipt["plan"], receipt["argv"]
fix = [e for e in json.loads((root / "patches/MANIFEST.json").read_bytes())["patches"]
       if e["status"] == "export-fix" and e.get("flare_revision") == "a0df39ba0943e6fa75072600f3da433b0c1167f5"]
assert [e["path"] for e in fix] == ["patches/stack-075/flare-roce-load-programs-954.patch"]
assert receipt["export_fixes_sha256"] == [e["sha256"] for e in fix]
if variant == "text":
    assert plan["language_model_only"] is True and plan["image_concurrency"] == 0
    assert "--language-model-only" in argv and "--image-concurrency" not in argv
    assert "recipes_patch_sha256" not in receipt
else:
    assert plan["language_model_only"] is False and plan["image_concurrency"] == 1
    assert "--language-model-only" not in argv and argv[argv.index("--image-concurrency") + 1] == "1"
primary = Path(receipt["core_primary"])
assert primary.is_relative_to(root / "cores") and primary.is_file()
digest = sha(primary)
assert receipt["core_primary_sha256"] == digest
binary = root / "native" / varm / "flare"
inspect = subprocess.run([str(binary), "inspect", str(primary), "--json", "--graphs", "--frontend",
                          "--publisher-keys", str(root / "development-publisher.json"),
                          "--trust-store", str(root / "trust.toml"), "--core-cache", str(root / "cores")],
                         check=True, capture_output=True, cwd=root)
(d / "inspect.json").write_bytes(inspect.stdout)
info = json.loads(inspect.stdout)
assert info["core"]["signatures_verified"] is True
assert [tuple(r["architecture"]) for r in info["ranks"]] == [(12, 1), (12, 1)]
if variant == "text":
    assert info.get("vision") is None
else:
    assert isinstance(info.get("vision"), dict) and info["vision"].get("feature_slots") == 1, info.get("vision")
profile = root / "development-publisher.json"
entries = json.loads(profile.read_bytes())
assert len(entries) == 1 and entries[0]["namespace"] == "local-development"
state = {
    "core_primary": str(primary),
    "core_primary_sha256": digest,
    "publisher_profile_sha256": sha(profile),
    "key_fingerprint": hashlib.sha256(bytes(entries[0]["public_key"])).hexdigest(),
    "core_id": info["core"]["core_id"],
    "export_receipt": str(receipt_path),
    "export_receipt_sha256": sha(receipt_path),
}
verify_export_receipt(load_recipe(root / "recipes/flare-glm53.json"), state)
others = [json.loads((root / "local/accepted-core.json").read_bytes())]
text_state = w / "text/accepted-core.json"
if variant == "vision" and text_state.is_file():
    others.append(json.loads(text_state.read_bytes()))
for other in others:
    assert other["core_id"] != state["core_id"] and other["core_primary"] != state["core_primary"]
(d / "accepted-core.json").write_text(json.dumps(state, indent=2) + "\n")
print(json.dumps({"variant": variant, "core_id": state["core_id"], "primary_sha256": digest,
                  "device_bytes": [r["device_bytes"] for r in info["ranks"]],
                  "mapped_host_bytes": [r["mapped_host_bytes"] for r in info["ranks"]],
                  "vision": info.get("vision")}))
