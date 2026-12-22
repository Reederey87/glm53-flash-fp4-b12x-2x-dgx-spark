"""Usage: verdict.py LIVE_DIR. T (v0.7.8 + ported cap, cap 512) against same-day V, both measured in this window (gate.txt).
Writes LIVE_DIR/verdict.json. ADOPT-READY (exit 0): every speed family and c8 PASS and every other gate passes.
REVIEW (exit 0): no FAIL and every other gate passes, but some family is INCONCLUSIVE (a median between -4% and -2%
or a point below -4%): reported for the owner. REJECT (exit 3) otherwise. Production stays V in every case;
adopting T is an owner decision, with observed_kv_tokens = round(mean T pool) as its baseline."""
import json
import math
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, "scripts")
import flare_compare as bench
import flare_mixed_compare as mixed
from flare_arrival_bench import during, summarize as arrival_summary

live = Path(sys.argv[1])
EPS = 1e-9  # floating-point slack at the -2 / -4 boundaries


def p99(seq):
    return sorted(seq)[math.ceil(len(seq) * 0.99) - 1]


def pool_of(path):
    rows = [line.split() for line in path.read_text().splitlines() if line.startswith("flare_total_kv_tokens ")]
    assert len(rows) == 1
    return int(rows[0][1])


def arrivals_of(d):
    """Recomputed from the raw rows, never from the client's own summary: each rep has one cold prompt, one full
    decode and every arrival index once; overlap is judged from that rep's decode delivery times. Returns the
    manifest, the summary and the request fingerprints (which must match between arms)."""
    lines = [json.loads(x) for x in (d / "arrival.jsonl").read_text().splitlines()]
    manifests = [x["manifest"] for x in lines if "manifest" in x]
    assert len(manifests) == 1 and sum("summary" in x for x in lines) == 1, "arrival receipt incomplete"
    man = manifests[0]
    rows = [x for x in lines if "kind" in x]
    assert len(rows) == man["reps"] * (man["arrivals"] + 2), "arrival rows missing or extra"
    judged = []
    for rep in range(man["reps"]):
        mine = [x for x in rows if x["rep"] == rep]
        decodes = [x for x in mine if x["kind"] == "decode"]
        assert len(decodes) == 1 and sum(x["kind"] == "cold" for x in mine) == 1, f"rep {rep}: cold or decode missing"
        deliveries = decodes[0]["delivery_times_s"]
        assert decodes[0]["completion_tokens"] == man["decode_tokens"] and deliveries, f"rep {rep}: decode incomplete"
        arr = sorted((x for x in mine if x["kind"] == "arrival"), key=lambda x: x["index"])
        assert [x["index"] for x in arr] == list(range(man["arrivals"])), f"rep {rep}: arrivals missing"
        judged += [dict(x, during_decode=during(x, deliveries)) for x in arr]
    requests = sorted(((x["kind"], x["rep"], x.get("index"), x["input_sha256"]) for x in rows), key=str)
    return man, arrival_summary(judged, man["limit_s"]), requests


def arm(d):
    m, rows = bench.load(d / "speed.jsonl", "flare")
    m.pop("arm_evidence", None)
    mix = mixed.load(d / "mixed.jsonl", "balanced")
    gaps = []
    for (rep, case, key), r in mix[1].items():
        if not key.startswith("decode"):
            continue
        a, b = mix[2][rep, case]["overlap"]["prompt_interval_s"]
        t = r["delivery_times_s"]
        gaps += [(v - u) * 1000 for u, v in zip(t, t[1:]) if a <= u <= v <= b]
    return (m, rows), mix, p99(gaps), arrivals_of(d)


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


T, t_mix, t_p99, (t_arr_manifest, t_arrival, t_requests) = arm(live / "t")
V, v_mix, v_p99, (v_arr_manifest, v_arrival, v_requests) = arm(live / "v")
mixed.compare(v_mix, t_mix)  # same mixed workload: manifest, inputs and prompt counts
assert t_arr_manifest == v_arr_manifest and t_requests == v_requests, "arrival clients differ between arms"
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
# Owner decision 2026-12-22: the arrival limit is relative, T's time-to-first-output p99 no worse than same-day V's.
valid = lambda a: a["all_during_decode"] is True and a["arrivals"] == 60
arrival_ok = valid(t_arrival) and valid(v_arrival) and t_arrival["ttft_p99_s"] <= v_arrival["ttft_p99_s"]
smoke = {k: json.loads((live / f"{k}-smoke.json").read_text()) for k in ("t1", "t2", "t3")}
startup_images = all(len(s) == 8 and all(c["passed"] is True for c in s)
                     and any(c["name"] == "image_known_answer" for c in s) for s in smoke.values())
def read(path, *keys):
    """A missing, partial or malformed image receipt reads as a failure (REJECT), never a crash."""
    try:
        value = json.loads(path.read_text())
        for k in keys:
            value = value[k]
        return value
    except (OSError, ValueError, KeyError, TypeError):
        return None


def rc(path):
    try:
        return int(path.read_text())
    except (OSError, ValueError):
        return None


images = {"startup_8_of_8_each_t_start": startup_images,
          "solo_rc": rc(live / "solo.rc"), "coco_rc": rc(live / "coco.rc"),
          "solo_passed": read(live / "solo.json", "passed") is True,
          "coco_passed": read(live / "coco/scores.json", "summary", "passed") is True}
images_ok = (startup_images and images["solo_rc"] == 0 and images["coco_rc"] == 0
             and images["solo_passed"] and images["coco_passed"])
fails = [k for k, x in speed.items() if x["verdict"] == "FAIL"] + (["c8"] if c8["verdict"] == "FAIL" else [])
fails += [] if mixed_ok else ["mixed_overlap_p99"]
fails += [] if arrival_ok else ["arrival_ttft_p99"]
fails += [] if capacity["pass"] else ["capacity"]
fails += [] if images_ok else ["images"]
inconclusive = [k for k, x in {**speed, "c8": c8}.items() if x["verdict"] == "INCONCLUSIVE"]
decision = "REJECT" if fails else ("REVIEW" if inconclusive else "ADOPT-READY")
out = {"speed": speed, "c8_aggregate_decode_and_e2e": c8,
       "mixed_overlap_p99_ms": {"t": round(t_p99, 2), "v": round(v_p99, 2)}, "mixed_pass": mixed_ok,
       "arrival": {"t": t_arrival, "v": v_arrival}, "arrival_pass": arrival_ok,
       "capacity": capacity, "images": images, "images_pass": images_ok,
       "inconclusive": inconclusive, "reject_reasons": fails, "decision": decision,
       # The adopt baseline (gate.txt): the mean T pool rounded half up to a whole token count.
       "observed_kv_tokens": int(t_mean + 0.5),
       "conditions": "T measured first (t1 fresh store, after the build), V second (v1 fresh throwaway store); "
                     "one order, no ABBA; tailnet clients were not blocked"}
(live / "verdict.json").write_text(json.dumps(out, indent=2, default=str))
print(json.dumps({"decision": out["decision"], "reject_reasons": fails, "inconclusive": out["inconclusive"]}))
sys.exit(3 if fails else 0)
