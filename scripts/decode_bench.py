#!/usr/bin/env python3
"""Repeated decode benchmark for the MTP-depth window (stdlib only).

The full speed matrix (`speed_smoke.py`) is one batch per concurrency: fine as a
smoke, too noisy to decide a 2–12 % decode change. This script runs a fixed
workload at c=1,2,4,8 with N repetitions each, reports the median aggregate and
per-request rates, and records speculative acceptance for the run.

It never gates on its own; `compare_gate.py` applies the pre-registered rule.
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import threading
import time
import urllib.request
from datetime import datetime, timezone

from flare_arm_evidence import load_pair
from spec_metrics import counter_delta, parse_counters, parse_per_position, per_position_delta

CODE_PROMPT = (
    "Write a Python function `merge_intervals(intervals)` that merges overlapping "
    "closed intervals, handles an empty list, sorts by start, and returns a new list. "
    "Include a short docstring and three doctest examples."
)


def sse(url: str, body: dict) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    t0 = time.perf_counter()
    first = None
    usage: dict = {}
    with urllib.request.urlopen(req, timeout=1800) as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data: "):
                continue
            payload = line[6:]
            if payload == "[DONE]":
                break
            try:
                chunk = json.loads(payload)
            except json.JSONDecodeError:
                continue
            if chunk.get("usage"):
                usage = chunk["usage"]
            for ch in chunk.get("choices") or []:
                delta = ch.get("delta") or {}
                if delta.get("content") or delta.get("reasoning_content") or delta.get("reasoning"):
                    if first is None:
                        first = time.perf_counter()
    return {"first": first, "end": time.perf_counter(), "usage": usage}


def metrics(base: str) -> str:
    with urllib.request.urlopen(f"{base}/metrics", timeout=10) as response:
        return response.read().decode()


def acceptance(before: str, after: str) -> dict:
    engine = "flare" if "flare_speculative_drafts_total{" in before + after else "vllm"
    positions = {}
    if engine == "flare":
        start, end = parse_per_position(before), parse_per_position(after)
        if not start or not end:
            raise ValueError("missing Flare position scrape")
        positions = per_position_delta(start, end)
    if positions and "flare_draft_request_rounds_total " not in before + after:
        # Position-only exporters offer one depth-1 token per draft-bearing round.
        drafts = positions["1"]["offered"]
        accepted = sum(p["accepted"] for p in positions.values())
        offered = sum(p["offered"] for p in positions.values())
        if not drafts or not offered:
            raise ValueError("speculative counters did not advance")
    else:
        # Flare's aggregate verification counts exclude proposals clipped at EOS.
        counts = counter_delta(parse_counters(before, engine), parse_counters(after, engine), engine)
        accepted, offered, drafts = counts["accepted"], counts["draft_tokens"], counts["drafts"]
    return {
        "accepted": accepted, "draft_tokens": offered, "drafts": drafts,
        "accept_length": round(1 + accepted / drafts, 4),
        "accept_rate": round(accepted / offered, 4),
        "per_position_acceptance": positions,
    }


def one_round(base: str, model: str, conc: int, tokens: int) -> dict:
    out: list[dict] = []
    errs: list[str] = []
    lock = threading.Lock()

    def worker() -> None:
        try:
            r = sse(f"{base}/v1/chat/completions", {
                "model": model,
                "messages": [{"role": "user", "content": CODE_PROMPT}],
                "max_tokens": tokens, "temperature": 0.0, "stream": True,
                "stream_options": {"include_usage": True},
            })
            with lock:
                out.append(r)
        except Exception as exc:  # noqa: BLE001
            with lock:
                errs.append(repr(exc))

    m0 = metrics(base)
    t0 = time.perf_counter()
    threads = [threading.Thread(target=worker) for _ in range(conc)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    wall = time.perf_counter() - t0
    m1 = metrics(base)

    completion = sum(((r["usage"] or {}).get("completion_tokens") or 0) for r in out)
    spans = [r["end"] - (r["first"] or r["end"]) for r in out if r["first"]]
    agg = completion / wall if wall else 0.0
    per_req = statistics.mean([c / max(s, 1e-9) for c, s in
                               zip([((r["usage"] or {}).get("completion_tokens") or 0) for r in out], spans)]) \
        if spans else 0.0
    return {
        "concurrency": conc, "ok": len(out), "errors": errs,
        "completion_tokens": completion,
        "aggregate_tok_s": round(agg, 3),
        "per_request_tok_s": round(per_req, 3),
        **acceptance(m0, m1),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--model", default="nvidia/GLM-5.3-Flash-FP4-Local")
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--tokens", type=int, default=200)
    ap.add_argument("--concurrency", default="1,2,4,8")
    ap.add_argument("--label", required=True)
    ap.add_argument("--out", default="receipts")
    ap.add_argument("--arm-evidence", nargs=2, metavar=("HEAD", "WORKER"),
                    help="attach both pre-launch receipts for a Flare A/B window")
    args = ap.parse_args()
    base = args.base.rstrip("/")
    os.makedirs(args.out, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    result = {"label": args.label, "stamp": stamp, "base": base, "reps": args.reps,
              "tokens": args.tokens, "rounds": [], "medians": {}}

    if args.arm_evidence:
        result["arm_evidence"] = load_pair(args.arm_evidence)
    print(f"[b12x] decode bench {args.label}: {args.reps} reps at c={args.concurrency}")
    sse(f"{base}/v1/chat/completions", {"model": args.model,
        "messages": [{"role": "user", "content": "warmup"}], "max_tokens": 4,
        "temperature": 0.0, "stream": True, "stream_options": {"include_usage": True}})

    for conc in (int(x) for x in args.concurrency.split(",")):
        rounds = []
        for rep in range(args.reps):
            r = one_round(base, args.model, conc, args.tokens)
            r["rep"] = rep
            rounds.append(r)
            print(f"  c={conc} rep{rep}: {r['aggregate_tok_s']} tok/s agg, "
                  f"{r['per_request_tok_s']} per-req, accept_len={r['accept_length']}, "
                  f"accept_rate={r['accept_rate']}, ok={r['ok']}")
        result["rounds"].extend(rounds)
        good = [r for r in rounds if r["errors"] == [] and r["ok"] == conc]
        if not good:
            result["medians"][conc] = None
            continue
        result["medians"][conc] = {
            "aggregate_tok_s": round(statistics.median(r["aggregate_tok_s"] for r in good), 3),
            "per_request_tok_s": round(statistics.median(r["per_request_tok_s"] for r in good), 3),
            "accept_length": round(statistics.median(r["accept_length"] for r in good
                                                      if r["accept_length"] is not None), 4)
            if any(r["accept_length"] is not None for r in good) else None,
            "accept_rate": round(statistics.median(r["accept_rate"] for r in good
                                                    if r["accept_rate"] is not None), 4)
            if any(r["accept_rate"] is not None for r in good) else None,
            "n": len(good),
        }

    path = os.path.join(args.out, f"decode-{args.label}-{stamp}.json")
    with open(path, "w") as f:
        json.dump(result, f, indent=2)
    print(f"[b12x] wrote {path}")
    for conc, m in result["medians"].items():
        print(f"  median c={conc}: {m['aggregate_tok_s'] if m else 'N/A'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
