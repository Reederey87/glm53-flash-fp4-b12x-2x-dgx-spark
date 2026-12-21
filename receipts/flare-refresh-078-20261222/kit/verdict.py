"""Usage: verdict.py LIVE_DIR. T (stock v0.7.8, cap off) against same-day V, both measured in this window (gate.txt).
Writes LIVE_DIR/verdict.json and exits 0 for ADOPT-READY, 3 for REJECT. INCONCLUSIVE speed families are reported
for the owner and do not by themselves reject. Production stays V either way; adopting T is an owner decision."""
import json
import math
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, "scripts")
import flare_compare as bench
import flare_mixed_compare as mixed

live = Path(sys.argv[1])
EPS = 1e-9  # floating-point slack at the -2 / -4 boundaries


def p99(seq):
    return sorted(seq)[math.ceil(len(seq) * 0.99) - 1]


def pool_of(path):
    rows = [line.split() for line in path.read_text().splitlines() if line.startswith("flare_total_kv_tokens ")]
    assert len(rows) == 1
    return int(rows[0][1])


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
    arrival = [json.loads(x) for x in (d / "arrival.jsonl").read_text().splitlines()]
    summary = [x["summary"] for x in arrival if "summary" in x]
    assert len(summary) == 1
    return (m, rows), mix, p99(during), summary[0]


def e2e_c8(rows):
    """Median over reps of the within-batch median request time at c8 decode points."""
    out = {}
    for point in ("prose", "code"):
        reps = [st.median(r["elapsed_s"] for r in row["requests"])
                for (kind, _, c, p), row in rows.items() if kind == "decode" and c == 8 and p == point]
        out[point] = st.median(reps)
    return out


def family(changes):
    """changes: {(c, point): pct} against V. PASS: median >= -2 and no point below -4. FAIL: median below -4."""
    med = st.median(changes.values())
    below4 = sorted(k for k, x in changes.items() if x < -4 - EPS)
    if med < -4 - EPS:
        verdict = "FAIL"
    elif med >= -2 - EPS and not below4:
        verdict = "PASS"
    else:
        verdict = "INCONCLUSIVE"
    return {"median_pct": round(med, 2), "points_below_-4": below4, "verdict": verdict}


T, t_mix, t_p99, t_arrival = arm(live / "t")
V, v_mix, v_p99, v_arrival = arm(live / "v")
mixed.compare(v_mix, t_mix)  # same mixed workload: manifest, inputs and prompt counts
points = bench.compare(V, T)
speed = {}
for metric in ("per_request_prefill_tok_s", "aggregate_prompt_tok_s", "aggregate_tok_s", "per_request_decode_tok_s",
               "acceptance_length", "draft_accept_rate"):
    speed[metric] = family({(p["concurrency"], p["point"]): p["metrics"][metric]["median_change_pct"]
                            for p in points if metric in p["metrics"]
                            # Owner rule 2026-12-17: per-request decode is judged at c<=4; c8 is a queueing artefact.
                            and not (metric == "per_request_decode_tok_s" and p["concurrency"] == 8)})
agg = {("agg", p["point"]): p["metrics"]["aggregate_tok_s"]["median_change_pct"]
       for p in points if p["kind"] == "decode" and p["concurrency"] == 8}
v_e2e, t_e2e = e2e_c8(V[1]), e2e_c8(T[1])
c8 = family({**agg, **{("e2e", p): -100 * (t_e2e[p] / v_e2e[p] - 1) for p in v_e2e}})
pools = {k: pool_of(live / f"{k}-pool") for k in ("t1", "t2", "t3", "v1", "v2")}
t_mean = st.mean(pools[k] for k in ("t1", "t2", "t3"))
v_mean = st.mean(pools[k] for k in ("v1", "v2"))
capacity = {"pools": pools, "t_mean": t_mean, "v_mean": v_mean, "ratio": round(t_mean / v_mean, 4),
            "pass": t_mean >= 0.98 * v_mean and all(pools[k] >= 6200000 for k in ("t1", "t2", "t3"))}
mixed_ok = t_p99 <= 616
arrival_ok = t_arrival["ttft_p99_s"] <= 2.0 and t_arrival["all_during_decode"] is True and t_arrival["arrivals"] == 60
smoke = {k: json.loads((live / f"{k}-smoke.json").read_text()) for k in ("t1", "t2", "t3")}
startup_images = all(len(s) == 8 and all(c["passed"] is True for c in s)
                     and any(c["name"] == "image_known_answer" for c in s) for s in smoke.values())
solo = live / "solo.json"
coco = live / "coco/scores.json"
images = {"startup_8_of_8_each_t_start": startup_images,
          "solo_rc": int((live / "solo.rc").read_text()), "coco_rc": int((live / "coco.rc").read_text()),
          "solo_passed": solo.is_file() and json.loads(solo.read_text()).get("passed") is True,
          "coco_passed": coco.is_file() and json.loads(coco.read_text())["summary"].get("passed") is True}
images_ok = (startup_images and images["solo_rc"] == 0 and images["coco_rc"] == 0
             and images["solo_passed"] and images["coco_passed"])
fails = [k for k, x in speed.items() if x["verdict"] == "FAIL"] + (["c8"] if c8["verdict"] == "FAIL" else [])
fails += [] if mixed_ok else ["mixed_overlap_p99"]
fails += [] if arrival_ok else ["arrival_ttft_p99"]
fails += [] if capacity["pass"] else ["capacity"]
fails += [] if images_ok else ["images"]
out = {"speed": speed, "c8_aggregate_decode_and_e2e": c8,
       "mixed_overlap_p99_ms": {"t": round(t_p99, 2), "v": round(v_p99, 2)}, "mixed_pass": mixed_ok,
       "arrival": {"t": t_arrival, "v": v_arrival}, "arrival_pass": arrival_ok,
       "capacity": capacity, "images": images, "images_pass": images_ok,
       "inconclusive": [k for k, x in {**speed, "c8": c8}.items() if x["verdict"] == "INCONCLUSIVE"],
       "reject_reasons": fails, "decision": "REJECT" if fails else "ADOPT-READY"}
(live / "verdict.json").write_text(json.dumps(out, indent=2, default=str))
print(json.dumps({"decision": out["decision"], "reject_reasons": fails, "inconclusive": out["inconclusive"]}))
sys.exit(3 if fails else 0)
