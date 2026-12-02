"""Deterministic agent-cohort prompt-cache A/B harness for OpenAI-compatible Flare serving.

Models realistic multi-turn agent workloads (adapted from TensorFold's bench_cache_agents.py):
- Shared long system prefix across a cohort of concurrent/interleaved agent conversations
- Growing multi-turn conversation histories (appending each measured assistant reply)
- Interleaved noise one-off requests to exercise cache pressure and eviction
- Captures per-request TTFT, p99 ITL, prompt_tokens, cached_tokens, rebuilt_tokens,
  and run-local Flare speculative + per-position acceptance deltas, with exact A/B compare.
"""
import argparse
import hashlib
import json
from pathlib import Path
import random
import statistics
import time
import urllib.request

from spec_metrics import counter_delta, parse_counters, parse_per_position, per_position_delta

MODEL_DEFAULT = "nvidia/GLM-5.3-Flash-FP4-Local"

VOCAB_WORDS = (
    "telemetry", "scheduler", "checkpoint", "cluster", "latency", "throughput",
    "prefix", "manifest", "snapshot", "archive", "dispatch", "pipeline",
    "verification", "bandwidth", "memory", "kernel", "tensor", "routing",
    "context", "payload", "codec", "quorum", "storage", "metrics",
)


def digest(value) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


def build_system_prefix(seed: int, target_words: int, cohort_id: int = 0) -> str:
    rng = random.Random(f"agent-prefix-{seed}-{cohort_id}")
    body = " ".join(rng.choices(VOCAB_WORDS, k=max(32, target_words)))
    return f"System cohort {cohort_id} nonce {seed}. Reference specification:\n{body}"


def build_schedule(conversations: int, rounds: int, prefix_words: int, seed: int, one_offs_per_turn: int = 1):
    """Build deterministic interleaved schedule of agent turns and one-off noise requests."""
    shared_system = build_system_prefix(seed, prefix_words, cohort_id=0)
    histories = {
        c: [{"role": "system", "content": shared_system}]
        for c in range(conversations)
    }
    schedule = []
    for rnd in range(rounds):
        for conv in range(conversations):
            schedule.append({
                "kind": "agent",
                "conversation": conv,
                "round": rnd,
                "prompt": f"Round {rnd} for agent {conv} (seed {seed}): summarize status item {conv * 100 + rnd} concisely.",
            })
            for noise_idx in range(one_offs_per_turn):
                schedule.append({
                    "kind": "oneoff",
                    "conversation": None,
                    "round": rnd,
                    "noise_index": noise_idx,
                    "prompt": f"One-off query {seed}-{rnd}-{conv}-{noise_idx}: answer briefly with one sentence.",
                })
    return histories, schedule


def stream_chat(base: str, body: dict, timeout: float = 180.0):
    req = urllib.request.Request(
        base.rstrip("/") + "/v1/chat/completions",
        json.dumps(body).encode(),
        {"Content-Type": "application/json"},
    )
    sent = time.perf_counter()
    timestamps = []
    content_parts = []
    reasoning_parts = []
    usage = None
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        for raw in resp:
            line = raw.decode("utf-8", errors="replace").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            event = json.loads(payload)
            if event.get("usage"):
                usage = event["usage"]
            choices = event.get("choices") or []
            if choices:
                delta = choices[0].get("delta") or {}
                c = delta.get("content") or ""
                r = delta.get("reasoning_content") or ""
                if c or r:
                    timestamps.append(time.perf_counter())
                    if c:
                        content_parts.append(c)
                    if r:
                        reasoning_parts.append(r)
    end = time.perf_counter()
    if usage is None:
        raise ValueError("stream finished without usage payload")
    prompt_tokens = int(usage.get("prompt_tokens", 0))
    completion_tokens = int(usage.get("completion_tokens", 0))
    cached_tokens = int((usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0))
    rebuilt_tokens = max(0, prompt_tokens - cached_tokens)
    ttft_s = (timestamps[0] - sent) if timestamps else (end - sent)
    itls_ms = [(timestamps[i] - timestamps[i - 1]) * 1000.0 for i in range(1, len(timestamps))]
    p99_itl_ms = sorted(itls_ms)[max(0, int(0.99 * len(itls_ms)) - 1)] if itls_ms else 0.0
    assistant_msg = {"role": "assistant", "content": "".join(content_parts)}
    return {
        "prompt_tokens": prompt_tokens,
        "cached_tokens": cached_tokens,
        "rebuilt_tokens": rebuilt_tokens,
        "completion_tokens": completion_tokens,
        "ttft_s": ttft_s,
        "wall_s": end - sent,
        "p99_itl_ms": p99_itl_ms,
        "reply_sha256": digest(assistant_msg["content"]),
    }, assistant_msg


def summarize_rows(rows: list[dict]) -> dict:
    agent_rows = [r for r in rows if r["kind"] == "agent"]
    followup_rows = [r for r in agent_rows if r["round"] > 0]
    total_prompt = sum(r["prompt_tokens"] for r in agent_rows)
    total_cached = sum(r["cached_tokens"] for r in agent_rows)
    total_rebuilt = sum(r["rebuilt_tokens"] for r in agent_rows)
    f_prompt = sum(r["prompt_tokens"] for r in followup_rows)
    f_cached = sum(r["cached_tokens"] for r in followup_rows)
    return {
        "total_requests": len(rows),
        "agent_requests": len(agent_rows),
        "followup_requests": len(followup_rows),
        "agent_cache_hit_fraction": (total_cached / total_prompt) if total_prompt else 0.0,
        "followup_cache_hit_fraction": (f_cached / f_prompt) if f_prompt else 0.0,
        "total_rebuilt_tokens": total_rebuilt,
        "median_followup_ttft_s": statistics.median(r["ttft_s"] for r in followup_rows) if followup_rows else 0.0,
        "max_p99_itl_ms": max((r["p99_itl_ms"] for r in rows), default=0.0),
    }


def compare_receipts(baseline: dict, candidate: dict) -> dict:
    bs, cs = baseline["summary"], candidate["summary"]
    b_rows = baseline["rows"]
    c_rows = candidate["rows"]
    reply_matches = sum(
        1 for b, c in zip(b_rows, c_rows)
        if b["kind"] == c["kind"] and b["reply_sha256"] == c["reply_sha256"]
    )
    return {
        "baseline_label": baseline.get("label"),
        "candidate_label": candidate.get("label"),
        "rebuilt_tokens_delta": cs["total_rebuilt_tokens"] - bs["total_rebuilt_tokens"],
        "followup_cache_hit_delta": cs["followup_cache_hit_fraction"] - bs["followup_cache_hit_fraction"],
        "median_followup_ttft_ratio": (
            cs["median_followup_ttft_s"] / bs["median_followup_ttft_s"]
            if bs["median_followup_ttft_s"] > 0 else None
        ),
        "max_p99_itl_ms_delta": cs["max_p99_itl_ms"] - bs["max_p99_itl_ms"],
        "reply_exact_matches": reply_matches,
        "compared_rows": min(len(b_rows), len(c_rows)),
    }


def run_benchmark(args) -> dict:
    histories, schedule = build_schedule(
        args.conversations, args.rounds, args.prefix_words, args.seed, args.one_offs_per_turn
    )

    def fetch_metrics():
        with urllib.request.urlopen(args.base.rstrip("/") + "/metrics", timeout=10) as resp:
            raw = resp.read().decode()
            return parse_counters(raw, "flare"), parse_per_position(raw)

    before_c, before_pos = fetch_metrics()
    rows = []
    for idx, step in enumerate(schedule):
        if step["kind"] == "agent":
            messages = list(histories[step["conversation"]]) + [{"role": "user", "content": step["prompt"]}]
        else:
            messages = [{"role": "user", "content": step["prompt"]}]
        body = {
            "model": args.model,
            "messages": messages,
            "max_tokens": args.max_tokens,
            "temperature": 1.0,
            "top_p": 0.95,
            "seed": args.seed + idx,
            "stream": True,
            "stream_options": {"include_usage": True},
            "chat_template_kwargs": {"reasoning_effort": args.reasoning_effort},
        }
        metrics, assistant = stream_chat(args.base, body, timeout=args.timeout)
        if step["kind"] == "agent":
            histories[step["conversation"]].append({"role": "user", "content": step["prompt"]})
            histories[step["conversation"]].append(assistant)
        rows.append({"index": idx, **step, **metrics})
    after_c, after_pos = fetch_metrics()
    delta = counter_delta(before_c, after_c, "flare")
    report = {
        "schema": 1,
        "label": args.label,
        "settings": {
            "conversations": args.conversations,
            "rounds": args.rounds,
            "prefix_words": args.prefix_words,
            "one_offs_per_turn": args.one_offs_per_turn,
            "max_tokens": args.max_tokens,
            "seed": args.seed,
            "reasoning_effort": args.reasoning_effort,
        },
        "summary": summarize_rows(rows),
        "speculative_delta": delta,
        "acceptance_length": 1.0 + delta["accepted"] / delta["drafts"],
        "draft_accept_rate": delta["accepted"] / delta["draft_tokens"],
        "per_position_acceptance": per_position_delta(before_pos, after_pos) if (before_pos or after_pos) else {},
        "rows": rows,
    }
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    run_p = sub.add_parser("run")
    run_p.add_argument("--base", default="http://127.0.0.1:8001")
    run_p.add_argument("--model", default=MODEL_DEFAULT)
    run_p.add_argument("--label", required=True)
    run_p.add_argument("--conversations", type=int, default=4)
    run_p.add_argument("--rounds", type=int, default=3)
    run_p.add_argument("--prefix-words", type=int, default=2000)
    run_p.add_argument("--one-offs-per-turn", type=int, default=1)
    run_p.add_argument("--max-tokens", type=int, default=64)
    run_p.add_argument("--seed", type=int, default=20261201)
    run_p.add_argument("--reasoning-effort", default="low")
    run_p.add_argument("--timeout", type=float, default=180.0)
    run_p.add_argument("--out", type=Path, required=True)

    cmp_p = sub.add_parser("compare")
    cmp_p.add_argument("--baseline", type=Path, required=True)
    cmp_p.add_argument("--candidate", type=Path, required=True)
    cmp_p.add_argument("--out", type=Path)

    args = parser.parse_args(argv)
    if args.command == "run":
        report = run_benchmark(args)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report["summary"], indent=2))
        return 0
    baseline = json.loads(args.baseline.read_text())
    candidate = json.loads(args.candidate.read_text())
    diff = compare_receipts(baseline, candidate)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(diff, indent=2) + "\n")
    print(json.dumps(diff, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
