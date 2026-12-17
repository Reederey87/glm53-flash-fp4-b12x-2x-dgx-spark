"""Diagnose the matrix mixed-overlap failure: log instead of raise, report timings per size."""
import json, sys
sys.path.insert(0, "scripts")
import flare_vision_smoke as s

fails = []
s.require = lambda ok, reason: ok or fails.append(reason)
orig = s.overlap
def overlap(text, image, baseline):
    t0 = min(r["times"][0] for r in text)
    out = {"size": image["size"], "image_start": image["start"] - t0, "image_end": image["end"] - t0}
    out["text"] = [{"first": r["times"][0] - t0, "last": r["times"][-1] - t0, "n": len(r["times"]),
                    "in_image": sum(image["start"] < t < image["end"] for t in r["times"]),
                    "max_gap": max(b - a for a, b in zip(r["times"], r["times"][1:]))} for r in text]
    print(json.dumps(out), flush=True)
    return orig(text, image, baseline)
s.overlap = overlap
card = s.contract()
for rep in range(2):
    for i, size in enumerate(s.SIZES[1::2]):
        fails.clear()
        try:
            r = s.mixed(f"diag{rep}-mix-{i}", size, card["limits"], float(sys.argv[1]))
            print(json.dumps({"size": size, "p99": r["p99_s"], "max": r["max_s"], "bound": r["within_bound"], "fails": fails}), flush=True)
        except Exception as ex:
            print(json.dumps({"size": size, "error": repr(ex), "fails": fails}), flush=True)
