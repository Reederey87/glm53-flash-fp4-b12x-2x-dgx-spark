"""Usage: arm.py RANK LABEL t|v [OBSERVED_KV_TOKENS]   (rank stopped)
Appends one ledger block and writes the decision and pin for the named arm.
t: v0.7.8 + the ported cap patch (T arm), cap 512, a decision that serves images (startup image check on).
v: production V restored byte for byte from the preflight backup (decision and pin), ledger block arm V + cap 512."""
import datetime
import hashlib
import json
import os
import sys
from pathlib import Path as P

sys.path.insert(0, "scripts")
from flare_production import fingerprints, release_serves_images, validate_pin
from flare_run import RECIPE, apply_env_ledger, load_recipe, serving_command

e = P("local/cap-078-20261222")
backup = e / "before"
VARM = "1b719af9bda6960f2549c278b812c46b7a842b5578f1983a261d422eb0ed9cc3"
TREV = "4c89a8c92da7b4f54bf927141b76bcf8487c9c3d"
TPATCH = "patches/flare-078-mixed-prefill-cap.patch"
CORE = "cdcf80016270037c562cb6536db4c45f72633f5c66b38c6b1d581e3b6626c547"
rank, label, variant, *rest = sys.argv[1:]
assert rank in ("0", "1") and variant in ("t", "v")
assert label in ("t1", "t2", "t3", "v1", "v2", "v3", "revert", "failback", "adopt")
observed = int(rest[0]) if rest else None
assert (observed is not None) == (label == "adopt") and (observed is None or observed > 0)
sha = lambda b: hashlib.sha256(b).hexdigest()
dump = lambda x: (json.dumps(x, indent=2, sort_keys=True) + "\n").encode()


def save(p, b):
    tmp = p.with_name(p.name + ".stage-" + str(os.getpid()))
    with tmp.open("xb") as f:
        f.write(b)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(p)


ledger, pin, decision = P(".env"), P("local/production-pin.json"), P("local/production-decision.json")
core = P("local/accepted-core.json").read_bytes()
assert json.loads(core)["core_id"] == CORE
before = (backup / ".env").read_bytes()
prior = ledger.read_bytes()
assert prior.startswith(before)
# Only this window's blocks follow the backup.
extra = [x for x in prior[len(before):].splitlines()
         if x and not x.startswith((b"#", b"FLARE_NATIVE_ARM=", b"FLARE_SCHEDULER_MIXED_PREFILL_MAX_TOKENS="))]
assert not extra, extra
arm = json.loads((e / "stock/artifact.json").read_bytes())["arm"] if variant == "t" else VARM
cap = "512"
now = datetime.datetime.now(datetime.timezone.utc).isoformat()
what = ("T: Flare v0.7.8 4c89a8c9 (wire 13) + ported cap patch, cap 512, serving V's vision core cdcf8001 (D2 pairing)."
        if variant == "t" else "V: Flare a0df39ba + cap 512 (arm 1b719af9), vision core cdcf8001.")
block = f"""
# --- cap-078-20261222 {label} {variant} {now} ---
# {what}
# Independent variable: the serving binary (a0df39ba + cap -> 4c89a8c9 + ported cap), cap 512 both. Frozen: core, recipe, checkpoint.
# Gate: receipts/flare-cap-078-20261222/gate.txt. Rollback: FLARE_NATIVE_ARM={VARM} with cap 512 and the window backup.
FLARE_NATIVE_ARM={arm}
FLARE_SCHEDULER_MIXED_PREFILL_MAX_TOKENS={cap}
""".encode()
recipe = apply_env_ledger(load_recipe(RECIPE), (prior + block).decode())
assert recipe["native_arm"] == arm
assert recipe.get("scheduler_mixed_prefill_max_tokens") == 512
assert recipe.get("vision") is True and recipe.get("image_concurrency") == 1
actual = fingerprints(recipe, core)
cmd = serving_command(recipe, int(rank), json.loads(core))
assert cmd[cmd.index("--scheduler-mixed-prefill-max-tokens") + 1] == "512"
if variant == "v":
    decbytes = (backup / decision).read_bytes()
    pinbytes = (backup / pin).read_bytes()
else:
    m = json.loads(P("native", arm, "manifest.json").read_bytes())
    assert m["flare_binary_revision"] == TREV and m["patch_path"] == TPATCH and m["supports_mixed_prefill_cap"] is True
    assert m["patch_sha256"] == sha(P(TPATCH).read_bytes())
    orig = json.loads((backup / decision).read_bytes())
    window = ["P1-3 window verdict (receipts/flare-cap-078-20261222/gate.txt)", "Owner adopt decision for v0.7.8 + cap"]
    if label == "adopt":
        # switch.sh wrote the same record on both ranks: the verdict's decision, its inconclusive gates and the go.
        rec = json.loads((e / "adopt.json").read_bytes())
        go = rec["owner_go"]
        assert rec["observed_kv_tokens"] == observed and go["words"].strip()
        assert rec["decision"] == "ADOPT-READY" or (rec["decision"] == "REVIEW" and rec["inconclusive"])
        # An inconclusive gate stays open in production, with the owner's disposition beside it.
        window = [f"P1-3 REVIEW gate left inconclusive by the window: {k} (owner go {go['date']}: {go['words']})"
                  for k in rec["inconclusive"]]
    dec = {k: orig[k] for k in ("schema", "checkpoint_revision", "minimum_kv_tokens", "full_qualification_kv_target",
                                "core_id", "core_primary_sha256")}
    dec.update(native_arm=arm, previous_native_arm=VARM, flare_binary_revision=TREV, binary_sha256=m["binary_sha256"],
               image_concurrency=1, status="approved-provisional", approved_by_user=True,
               approval_date=rec["owner_go"]["date"] if label == "adopt" else "2026-12-21",
               approval=(f"Owner go to adopt Flare v0.7.8 + cap 512 after the P1-3 window verdict {rec['decision']} "
                         f"(local/cap-078-20261222/live/verdict.json sha256 {rec['verdict_sha256']}); "
                         f"D2 pairing with the ported cap. Owner: {rec['owner_go']['words']}"
                         if label == "adopt" else
                         "Owner goal 2026-12-21: A/B the Flare >= v0.7.8 refresh (TODO P1-3) against production V; "
                         "stock v0.7.8 failed mixed p99 (2026-12-22); owner chose the ported cap; arrival limit relative to V."),
               qualification="P1-3 window cap-078-20261222; receipts under local/cap-078-20261222/live.",
               # V's open gates stay open (non-empty, as capacity_floor requires); during the window its own two gates
               # are open; an adopt closes them but keeps every gate a REVIEW verdict left inconclusive.
               open_gates=orig["open_gates"] + window,
               rollback=f"V: arm {VARM} with cap 512, decision and pin from local/cap-078-20261222/before and the "
                        "original prefix store; previous: " + orig["rollback"])
    if label == "adopt":
        dec["observed_kv_tokens"] = observed
        dec["window_verdict"] = {k: rec[k] for k in ("decision", "inconclusive", "verdict_sha256", "owner_go")}
    decbytes = dump(dec)
    pinbytes = dump(dict(schema=1, decision_sha256=sha(decbytes), ranks={"0": actual, "1": actual}))
validate_pin(json.loads(pinbytes), decbytes, actual, int(rank))
assert release_serves_images(json.loads(decbytes), recipe) == (variant == "t")
assert ledger.read_bytes() == prior
with ledger.open("ab") as f:
    f.write(block)
    f.flush()
    os.fsync(f.fileno())
save(decision, decbytes)
save(pin, pinbytes)
print(json.dumps(dict(label=label, variant=variant, arm=arm, decision=sha(decbytes), pin=sha(pinbytes),
                      recipe=actual["recipe_sha256"], core=json.loads(core)["core_id"])))
