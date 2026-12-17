"""Usage: verdict.py LIVE_DIR. Live V against today's C (window1 cp0 and cp3, same matrix, seed and mixed run id).
Writes LIVE_DIR/verdict.json and exits 0 for KEEP, 3 for REVERT. REVERT = a robust regression or a failed image check
(deploy-gate.txt); INCONCLUSIVE families keep V and are reported for the owner."""
import json, math, statistics as st, sys
from pathlib import Path

sys.path.insert(0, "scripts")
import flare_compare as bench, flare_mixed_compare as mixed

live = Path(sys.argv[1])
base = Path("local/flare-075-cap-20261217/window1")
C_POOLS = {"cp0": 6688256, "cp3": 6696448}  # window1 receipts; checked against the files below


def p99(seq):
    return sorted(seq)[math.ceil(len(seq) * 0.99) - 1]


def arm(d):
    m, rows = bench.load(d / "speed.jsonl", "flare")
    m.pop("arm_evidence", None)
    mix = mixed.load(d / "mixed.jsonl", "balanced")
    during = []
    for (rep, case, key), r in mix[1].items():
        if not key.startswith("decode"):
            continue
        a, b = mix[2][rep, case]["overlap"]["prompt_interval_s"]
        t = r["delivery_times_s"]
        during += [(v - u) * 1000 for u, v in zip(t, t[1:]) if a <= u <= v <= b]
    return (m, rows), mix, p99(during), pool_of(d / "pool")


def pool_of(path):
    rows = [l.split() for l in path.read_text().splitlines() if l.startswith("flare_total_kv_tokens ")]
    assert len(rows) == 1
    return int(rows[0][1])


EPS = 1e-9  # floating-point slack at the -2 / -4 boundaries


def e2e_c8(rows):
    """Median over reps of the within-batch median request time (TTFT + decode span) at c8 decode points."""
    out = {}
    for point in ("prose", "code"):
        reps = [st.median(r["elapsed_s"] for r in row["requests"])
                for (kind, _, c, p), row in rows.items() if kind == "decode" and c == 8 and p == point]
        out[point] = st.median(reps)
    return out


def family(changes):
    """changes: {ref: {(c, point): pct}}. PASS: both medians >= -2 and no point below -4 against both.
    FAIL (robust regression): both medians below -4. Otherwise INCONCLUSIVE."""
    meds = {ref: st.median(v.values()) for ref, v in changes.items()}
    keys = set.intersection(*(set(v) for v in changes.values()))
    both4 = sorted(k for k in keys if all(changes[ref][k] < -4 - EPS for ref in changes))
    if all(m < -4 - EPS for m in meds.values()):
        v = "FAIL"
    elif all(m >= -2 - EPS for m in meds.values()) and not both4:
        v = "PASS"
    else:
        v = "INCONCLUSIVE"
    return {"median_pct": {k: round(x, 2) for k, x in meds.items()}, "points_below_-4_both": both4, "verdict": v}


V, v_mix, v_p99, v_pool = arm(live / "v1")
refs = {name: arm(base / name) for name in ("cp0", "cp3")}
for name, (_, mix, _, pool) in refs.items():
    assert pool == C_POOLS[name], (name, pool)
    mixed.compare(mix, v_mix)  # same mixed workload: manifest, inputs and prompt counts
# Every V launch must meet the capacity rule, including the one kept in production.
# vm and vr are absent only when an earlier image phase failed (images then fail and the verdict is REVERT).
launch_pools = {k: pool_of(live / f"{k}-pool") if (live / f"{k}-pool").is_file() else None for k in ("deploy", "vm", "vr")}
speed = {}
for metric in ("per_request_prefill_tok_s", "aggregate_prompt_tok_s", "aggregate_tok_s", "per_request_decode_tok_s",
               "acceptance_length", "draft_accept_rate"):
    changes = {}
    for name, (R, _, _, _) in refs.items():
        points = bench.compare(R, V)
        changes[name] = {(p["concurrency"], p["point"]): p["metrics"][metric]["median_change_pct"]
                         for p in points if metric in p["metrics"]
                         # Owner rule 2026-12-17: per-request decode is judged at c<=4; c8 is a queueing artefact.
                         and not (metric == "per_request_decode_tok_s" and p["concurrency"] == 8)}
    speed[metric] = family(changes)
c8 = {}
for name, (R, _, _, _) in refs.items():
    agg = {(p["concurrency"], p["point"]): p["metrics"]["aggregate_tok_s"]["median_change_pct"]
           for p in bench.compare(R, V) if p["kind"] == "decode" and p["concurrency"] == 8}
    ref_e2e, v_e2e = e2e_c8(R[1]), e2e_c8(V[1])
    c8[name] = {**{("agg", k[1]): x for k, x in agg.items()},
                **{("e2e", p): -100 * (v_e2e[p] / ref_e2e[p] - 1) for p in ref_e2e}}
c8_family = family(c8)
cmean = st.mean(C_POOLS.values())
capacity = {"pools": launch_pools, "ratio_to_C_mean": {k: round(x / cmean, 4) for k, x in launch_pools.items() if x is not None},
            "pass": all(x is not None and x >= 0.93 * cmean and x >= 6200000 for x in launch_pools.values())}
assert v_pool == launch_pools["deploy"]
mixed_ok = v_p99 <= 616
images = json.loads((live / "images.json").read_text())
images_ok = (set(images["phases"]) == {"solo", "matrix", "replay", "coco"}
             and all(type(x["rc"]) is int and x["rc"] == 0 for x in images["phases"].values())
             and images.get("coco_passed") is True
             and all((live / f"{p}.json").is_file() and json.loads((live / f"{p}.json").read_text()).get("passed") is True
                     for p in ("solo", "matrix", "replay")))
fails = [k for k, x in speed.items() if x["verdict"] == "FAIL"] + (["c8"] if c8_family["verdict"] == "FAIL" else [])
fails += [] if mixed_ok else ["mixed_overlap_p99"]
fails += [] if capacity["pass"] else ["capacity"]
fails += [] if images_ok else ["images"]
out = {"speed": speed, "c8_aggregate_decode_and_e2e": c8_family, "mixed_overlap_p99_ms": round(v_p99, 2),
       "mixed_pass": mixed_ok, "capacity": capacity, "images": images, "images_pass": images_ok,
       "inconclusive": [k for k, x in {**speed, "c8": c8_family}.items() if x["verdict"] == "INCONCLUSIVE"],
       "revert_reasons": fails, "decision": "REVERT" if fails else "KEEP"}
(live / "verdict.json").write_text(json.dumps(out, indent=2, default=str))
print(json.dumps({"decision": out["decision"], "revert_reasons": fails, "inconclusive": out["inconclusive"]}))
sys.exit(3 if fails else 0)
