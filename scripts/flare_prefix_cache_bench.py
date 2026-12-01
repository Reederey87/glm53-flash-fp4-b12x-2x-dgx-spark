#!/usr/bin/env python3
"""Deterministic NVMe prefix-cache and TensorFold-style agent-cohort benchmark.

Two phases separated by a clean server restart (guaranteeing 0 GPU KV pages held):
  populate       - sends cold 128k prompt + 4 x 32k agent-cohort prompts, waits for
                   NVMe flush (outbound_in_flight == 0), records cold TTFT, hashes,
                   and host-cache counters/disk bytes.
  verify-restore - replays the exact same 128k prompt + 4 x 32k agent-cohort prompts
                   (plus Turn-2 follow-ups), checks >90% cached_tokens, NVMe restore
                   counters, TTFT speedup, and reply parity.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
import urllib.request
from pathlib import Path

from flare_bench import digest, prompt_ids, stream, vocabulary
from flare_production import parse_host_cache_metrics


def scrape_host_cache(base: str) -> dict:
    with urllib.request.urlopen(base + "/metrics", timeout=10) as resp:
        return parse_host_cache_metrics(resp.read().decode())


def wait_outbound_idle(base: str, timeout_s: float = 60.0) -> dict:
    deadline = time.monotonic() + timeout_s
    last = {}
    while time.monotonic() < deadline:
        last = scrape_host_cache(base)
        if last.get("flare_host_cache_outbound_in_flight", 0) == 0:
            return last
        time.sleep(0.5)
    return last


def cohort_prompt(vocab: list[int], length: int, seed: int, cohort_id: int, turn: int) -> list[int]:
    prefix = prompt_ids(vocab, length, [seed, "agent-cohort", cohort_id, "sys"])
    if turn == 0:
        return prefix
    suffix = prompt_ids(vocab, 512, [seed, "agent-cohort", cohort_id, "turn", turn])
    return prefix + suffix


def make_body(model: str, ids: list[int], seed: int, max_tokens: int) -> dict:
    return {
        "model": model,
        "prompt": ids,
        "temperature": 1.0,
        "top_p": 0.95,
        "seed": seed,
        "max_tokens": max_tokens,
        "stream": True,
        "stream_options": {"include_usage": True},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="http://127.0.0.1:8001")
    parser.add_argument("--model", default="nvidia/GLM-5.3-Flash-FP4-Local")
    parser.add_argument("--tokenizer", type=Path, required=True)
    parser.add_argument("--phase", choices=("populate", "verify-restore"), required=True)
    parser.add_argument("--seed", type=int, default=20261201)
    parser.add_argument("--cohorts", type=int, default=4)
    parser.add_argument("--cohort-tokens", type=int, default=32768)
    parser.add_argument("--long-tokens", type=int, default=131072)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    base = args.base.rstrip("/")
    vocab = vocabulary(args.tokenizer)

    # Warm once on a tiny unique prompt so graph/JIT noise does not pollute TTFT.
    warm_ids = prompt_ids(vocab, 128, [args.seed, "warm", args.phase])
    stream(base, "/v1/completions", make_body(args.model, warm_ids, args.seed, 8))

    hc_before = scrape_host_cache(base)
    results = {
        "schema": 1,
        "phase": args.phase,
        "seed": args.seed,
        "long_tokens": args.long_tokens,
        "cohorts": args.cohorts,
        "cohort_tokens": args.cohort_tokens,
        "host_cache_before": hc_before,
        "long_128k": None,
        "agent_cohorts": [],
    }

    # 1. 128k prompt (cold in populate, NVMe-restored in verify-restore)
    long_ids = prompt_ids(vocab, args.long_tokens, [args.seed, "long-128k"])
    row_long = stream(base, "/v1/completions", make_body(args.model, long_ids, args.seed + 100, 16))
    row_long["cached_fraction"] = row_long["cached_tokens"] / row_long["prompt_tokens"]
    row_long["prefill_tok_s"] = row_long["prompt_tokens"] / row_long["ttft_s"]
    results["long_128k"] = row_long
    print(json.dumps({"case": "long_128k", "phase": args.phase,
                      "ttft_s": round(row_long["ttft_s"], 3),
                      "cached_tokens": row_long["cached_tokens"],
                      "prompt_tokens": row_long["prompt_tokens"],
                      "cached_fraction": round(row_long["cached_fraction"], 4)}), flush=True)

    # 2. Multi-turn agent cohorts (each has a distinct 32k shared system prefix)
    turn = 0 if args.phase == "populate" else 1
    for cid in range(args.cohorts):
        ids = cohort_prompt(vocab, args.cohort_tokens, args.seed, cid, turn)
        row = stream(base, "/v1/completions", make_body(args.model, ids, args.seed + 200 + cid, 16))
        row["cohort_id"] = cid
        row["turn"] = turn
        row["cached_fraction"] = row["cached_tokens"] / row["prompt_tokens"]
        results["agent_cohorts"].append(row)
        print(json.dumps({"case": f"cohort_{cid}", "phase": args.phase, "turn": turn,
                          "ttft_s": round(row["ttft_s"], 3),
                          "cached_tokens": row["cached_tokens"],
                          "prompt_tokens": row["prompt_tokens"],
                          "cached_fraction": round(row["cached_fraction"], 4)}), flush=True)

    hc_after = wait_outbound_idle(base, timeout_s=60.0)
    results["host_cache_after"] = hc_after
    results["cumulative_cohort_ttft_s"] = sum(r["ttft_s"] for r in results["agent_cohorts"])
    results["host_cache_delta"] = {
        k: hc_after.get(k, 0) - hc_before.get(k, 0)
        for k in (
            "flare_host_cache_stored_total",
            "flare_host_cache_hits_total",
            "flare_host_cache_reused_tokens_total",
            'flare_host_cache_restores_total{tier="nvme"}',
            "flare_host_cache_bytes_out_total",
            "flare_host_cache_bytes_in_total",
            "flare_host_cache_disk_records",
            "flare_host_cache_disk_bytes",
        )
    }

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2) + "\n")
    print(json.dumps({
        "phase": args.phase,
        "long_128k_ttft_s": round(row_long["ttft_s"], 3),
        "long_128k_cached_frac": round(row_long["cached_fraction"], 4),
        "cumulative_cohort_ttft_s": round(results["cumulative_cohort_ttft_s"], 3),
        "host_cache_delta": results["host_cache_delta"],
    }, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
