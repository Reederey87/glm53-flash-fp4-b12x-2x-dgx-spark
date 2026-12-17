"""Usage: pin.py RANK LABEL vision|control (rank staged and stopped). Appends one ledger block and writes decision and pin."""
import datetime, hashlib, json, os, sys
from pathlib import Path as P
sys.path.insert(0, "scripts")
from flare_production import fingerprints, validate_pin
from flare_run import serving_command, load_recipe, RECIPE, apply_env_ledger

d = P("local/vision-075-20261217"); backup = d / "before"
control = "f754cd21a98d110ef0fac06e5957938acb2eb5a0ad14653747652c588a21b551"
rev = "a0df39ba0943e6fa75072600f3da433b0c1167f5"
cap_sha = "0714e51279fad1b7e18ab31789039975ea16e540000a316a547902203ad87029"
rank, label, variant = sys.argv[1:]
assert rank in ("0", "1") and variant in ("vision", "control")
assert label in ("deploy", "vm", "vr", "revert", "failback")
sha = lambda b: hashlib.sha256(b).hexdigest()


def save(p, b):
    tmp = p.with_name(p.name + ".stage-" + str(os.getpid()))
    with tmp.open("xb") as f:
        f.write(b); f.flush(); os.fsync(f.fileno())
    tmp.replace(p)


dump = lambda x: (json.dumps(x, indent=2, sort_keys=True) + "\n").encode()
ledger, pin, decision = P(".env"), P("local/production-pin.json"), P("local/production-decision.json")
core = P("local/accepted-core.json").read_bytes()
recipe_bytes = P("recipes/flare-glm53.json").read_bytes()
source = backup if variant == "control" else d / "vision"
assert core == (source / ("local/accepted-core.json" if variant == "control" else "accepted-core.json")).read_bytes()
assert recipe_bytes == (source / ("recipes/flare-glm53.json" if variant == "control" else "recipe-flare-glm53.json")).read_bytes()
before = (backup / ".env").read_bytes()
prior = ledger.read_bytes()
assert prior.startswith(before)
extra = [x for x in prior[len(before):].splitlines()
         if x and not x.startswith((b"#", b"FLARE_NATIVE_ARM=", b"FLARE_SCHEDULER_MIXED_PREFILL_MAX_TOKENS="))]
assert not extra, extra
arm = control if variant == "control" else json.loads((d / "capped/artifact.json").read_bytes())["arm"]
now = datetime.datetime.now(datetime.timezone.utc).isoformat()
what = ("Restore production C (arm f754cd21, text core 61367345)." if variant == "control" else
        "Production V: Flare a0df39ba + cap 512 (wire 11) serving the stack-075 vision core.")
block = f"""
# --- vision-075-deploy-20261217 {label} {variant} {now} ---
# {what}
# Owner go 2026-12-17: deploy V, then live speed smoke and image checks; revert to C on a robust regression or failed image check.
# Gate: receipts/flare-vision-075-20261217/deploy-gate.txt. Rollback: FLARE_NATIVE_ARM={control} with cap 512 and window-1 backup files.
FLARE_NATIVE_ARM={arm}
FLARE_SCHEDULER_MIXED_PREFILL_MAX_TOKENS=512
""".encode()
recipe = apply_env_ledger(load_recipe(RECIPE), (prior + block).decode())
assert recipe["native_arm"] == arm and recipe.get("scheduler_mixed_prefill_max_tokens") == 512
assert bool(recipe.get("vision")) == (variant == "vision")
actual = fingerprints(recipe, core)
cmd = serving_command(recipe, int(rank), json.loads(core))
assert cmd[cmd.index("--scheduler-mixed-prefill-max-tokens") + 1] == "512"
if variant == "control":
    decbytes = (backup / decision).read_bytes()
    pinbytes = (backup / pin).read_bytes()
else:
    m = json.loads(P("native", arm, "manifest.json").read_bytes())
    assert m["flare_binary_revision"] == rev and m["patch_sha256"] == cap_sha and m["supports_mixed_prefill_cap"] is True
    st = json.loads(core)
    orig = json.loads((backup / decision).read_bytes())
    dec = {k: orig[k] for k in ("schema", "checkpoint_revision", "minimum_kv_tokens", "full_qualification_kv_target")}
    dec.update(core_id=st["core_id"], core_primary_sha256=st["core_primary_sha256"], native_arm=arm,
               previous_native_arm=control, flare_binary_revision=rev, binary_sha256=m["binary_sha256"],
               mixed_prefill_max_tokens=512, mixed_prefill_patch_sha256=cap_sha,
               status="approved-provisional", approved_by_user=True, approval_date="2026-12-17",
               approval="Owner go 2026-12-17: deploy V (v0.7.5 capped binary + vision core) to production, then run the "
                        "live speed smoke and image checks; revert to C automatically on a robust regression or failed image check.",
               qualification="Live speed smoke and image checks after deploy, receipts under local/vision-075-deploy-20261217.",
               open_gates=orig["open_gates"] + ["Live V speed smoke and image checks (deploy-gate.txt)",
                                                "Owner review of the live V verdict"],
               rollback=f"C: arm {control} with cap 512, text core 61367345, window-1 backup files under "
                        "local/vision-075-20261217/before and the original prefix store; previous: " + orig["rollback"])
    decbytes = dump(dec)
    pinbytes = dump(dict(schema=1, decision_sha256=sha(decbytes), ranks={"0": actual, "1": actual}))
validate_pin(json.loads(pinbytes), decbytes, actual, int(rank))
assert ledger.read_bytes() == prior
with ledger.open("ab") as f:
    f.write(block); f.flush(); os.fsync(f.fileno())
save(decision, decbytes)
save(pin, pinbytes)
print(json.dumps(dict(label=label, variant=variant, arm=arm, decision=sha(decbytes), pin=sha(pinbytes),
                      recipe=actual["recipe_sha256"], core=json.loads(core)["core_id"])))
