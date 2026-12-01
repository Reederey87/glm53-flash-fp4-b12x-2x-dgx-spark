#!/usr/bin/env python3
"""Constrained-decode benchmark for host stops (#619) and strict JSON schema (#626).

Measures decode throughput, run-local speculative acceptance length & draft
accept rate (from Prometheus counter deltas), and exact stop/schema validity
across four deterministic workloads:
  1. unconstrained    - baseline plain chat decode (no stop, no grammar)
  2. host_stop_nohit  - decode with a non-matching stop sequence (#619 throughput)
  3. host_stop_hit    - decode that hits a mid-stream stop sequence (#619 validity)
  4. strict_json      - strict JSON schema structured output with reasoning (#626)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import time
import urllib.request
from pathlib import Path

from spec_metrics import counter_delta, parse_counters

UNCONSTRAINED_PROMPT = (
    "Explain in thorough technical detail how a B-tree differs from an LSM-tree "
    "for write-heavy NVMe workloads, covering compaction, read amplification, and tail latency."
)

STOP_HIT_PROMPT = (
    "List the first ten prime numbers, one per line, formatted strictly as "
    "'1. 2', '2. 3', '3. 5', and so on, with no extra commentary before or after."
)

JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "steps": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "title": {"type": "string"},
                    "detail": {"type": "string"},
                },
                "required": ["id", "title", "detail"],
                "additionalProperties": False,
            },
            "minItems": 4,
            "maxItems": 6,
        },
        "risk_level": {"type": "string", "enum": ["low", "medium", "high"]},
    },
    "required": ["summary", "steps", "risk_level"],
    "additionalProperties": False,
}

JSON_PROMPT = (
    "Plan a 5-step rollout checklist for upgrading a dual-node RDMA inference cluster "
    "with zero silent regressions. Think carefully, then emit the JSON matching the schema."
)


def validate_strict_json(payload: dict) -> None:
    if not isinstance(payload, dict):
        raise ValueError("strict_json output is not an object")
    if set(payload.keys()) != {"summary", "steps", "risk_level"}:
        raise ValueError(f"strict_json unexpected keys: {sorted(payload.keys())}")
    if not isinstance(payload["summary"], str) or not payload["summary"].strip():
        raise ValueError("strict_json summary must be a non-empty string")
    if payload["risk_level"] not in ("low", "medium", "high"):
        raise ValueError(f"strict_json invalid risk_level: {payload['risk_level']!r}")
    steps = payload["steps"]
    if not isinstance(steps, list) or not (4 <= len(steps) <= 6):
        raise ValueError(f"strict_json steps length out of bounds: {len(steps) if isinstance(steps, list) else type(steps)}")
    for step in steps:
        if not isinstance(step, dict) or set(step.keys()) != {"id", "title", "detail"}:
            raise ValueError(f"strict_json invalid step object: {step!r}")
        if type(step["id"]) is not int or not isinstance(step["title"], str) or not isinstance(step["detail"], str):
            raise ValueError(f"strict_json invalid step field types: {step!r}")


def stream_chat(base: str, body: dict, timeout: float = 300.0) -> dict:
    req = urllib.request.Request(
        base + "/v1/chat/completions",
        json.dumps(body).encode(),
        {"Content-Type": "application/json"},
    )
    t0 = time.perf_counter()
    first = None
    usage = None
    content_parts: list[str] = []
    reasoning_parts: list[str] = []
    finish_reason = None
    done = False
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        for raw in resp:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                done = True
                break
            chunk = json.loads(payload)
            if "error" in chunk:
                raise ValueError(str(chunk["error"]))
            if chunk.get("usage"):
                usage = chunk["usage"]
            for ch in chunk.get("choices") or []:
                if ch.get("finish_reason") is not None:
                    finish_reason = ch["finish_reason"]
                delta = ch.get("delta") or {}
                rc = delta.get("reasoning_content") or delta.get("reasoning") or ""
                ct = delta.get("content") or ""
                if rc or ct:
                    if first is None:
                        first = time.perf_counter()
                    if rc:
                        reasoning_parts.append(rc)
                    if ct:
                        content_parts.append(ct)
    end = time.perf_counter()
    if not done or first is None or not usage or not usage.get("completion_tokens"):
        raise ValueError("incomplete stream, output or usage evidence")
    span = end - first
    content = "".join(content_parts)
    reasoning = "".join(reasoning_parts)
    return {
        "prompt_tokens": usage["prompt_tokens"],
        "cached_tokens": (usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0),
        "completion_tokens": usage["completion_tokens"],
        "reasoning_tokens": (usage.get("completion_tokens_details") or {}).get("reasoning_tokens"),
        "ttft_s": first - t0,
        "elapsed_s": end - t0,
        "decode_span_s": span,
        "decode_tok_s": usage["completion_tokens"] / span if span > 0 else None,
        "wall_tok_s": usage["completion_tokens"] / (end - t0) if end > t0 else None,
        "finish_reason": finish_reason,
        "content": content,
        "reasoning_len": len(reasoning),
        "content_sha256": hashlib.sha256(content.encode()).hexdigest(),
    }


def scrape_counters(base: str, engine: str = "flare") -> dict:
    with urllib.request.urlopen(base + "/metrics", timeout=10) as resp:
        return parse_counters(resp.read().decode(), engine)


def safe_spec_delta(before: dict, after: dict, engine: str = "flare") -> dict:
    """Compute run-local acceptance stats; allow zero-draft runs (e.g. width-1 clamped baseline)."""
    try:
        delta = counter_delta(before, after, engine)
        return {
            **delta,
            "acceptance_length": 1.0 + delta["accepted"] / delta["drafts"],
            "draft_accept_rate": delta["accepted"] / delta["draft_tokens"],
        }
    except ValueError:
        raw = {
            "accepted": after["flare_accepted_draft_tokens_total"] - before["flare_accepted_draft_tokens_total"],
            "draft_tokens": after["flare_verification_draft_tokens_total"] - before["flare_verification_draft_tokens_total"],
            "drafts": after["flare_draft_request_rounds_total"] - before["flare_draft_request_rounds_total"],
            "rounds": after["flare_verification_request_rounds_total"] - before["flare_verification_request_rounds_total"],
        }
        raw["zero_draft_rounds"] = raw["rounds"] - raw["drafts"]
        raw["acceptance_length"] = 1.0 if raw["rounds"] > 0 and raw["drafts"] == 0 else None
        raw["draft_accept_rate"] = 0.0 if raw["rounds"] > 0 and raw["drafts"] == 0 else None
        return raw


def summarize_case(rows: list[dict]) -> dict:
    tok_s = [r["decode_tok_s"] for r in rows if r["decode_tok_s"] is not None]
    wall_tok_s = [r["wall_tok_s"] for r in rows if r["wall_tok_s"] is not None]
    acc_len = [r["spec"]["acceptance_length"] for r in rows if r["spec"].get("acceptance_length") is not None]
    acc_rate = [r["spec"]["draft_accept_rate"] for r in rows if r["spec"].get("draft_accept_rate") is not None]
    return {
        "reps": len(rows),
        "median_decode_tok_s": statistics.median(tok_s) if tok_s else None,
        "median_wall_tok_s": statistics.median(wall_tok_s) if wall_tok_s else None,
        "median_acceptance_length": statistics.median(acc_len) if acc_len else None,
        "median_draft_accept_rate": statistics.median(acc_rate) if acc_rate else None,
        "all_valid": all(r["valid"] for r in rows),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="http://127.0.0.1:8001")
    parser.add_argument("--model", default="nvidia/GLM-5.3-Flash-FP4-Local")
    parser.add_argument("--label", required=True)
    parser.add_argument("--reps", type=int, default=3)
    parser.add_argument("--decode-tokens", type=int, default=256)
    parser.add_argument("--seed", type=int, default=20261201)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    base = args.base.rstrip("/")

    # Warm once before measured reps.
    stream_chat(base, {
        "model": args.model,
        "messages": [{"role": "user", "content": "Say ready."}],
        "temperature": 1.0, "top_p": 0.95, "seed": args.seed,
        "max_tokens": 16, "stream": True, "stream_options": {"include_usage": True},
    })

    cases = ("unconstrained", "host_stop_nohit", "host_stop_hit", "strict_json")
    results: dict[str, list[dict]] = {name: [] for name in cases}

    for rep in range(args.reps):
        nonce = hashlib.sha256(f"{args.seed}:{rep}".encode()).hexdigest()[:16]

        for name in cases:
            body: dict = {
                "model": args.model,
                "temperature": 1.0,
                "top_p": 0.95,
                "seed": args.seed + rep,
                "stream": True,
                "stream_options": {"include_usage": True},
            }
            if name == "unconstrained":
                body["messages"] = [{"role": "user", "content": f"Session {nonce}. {UNCONSTRAINED_PROMPT}"}]
                body["max_tokens"] = args.decode_tokens
            elif name == "host_stop_nohit":
                body["messages"] = [{"role": "user", "content": f"Session {nonce}. {UNCONSTRAINED_PROMPT}"}]
                body["max_tokens"] = args.decode_tokens
                body["stop"] = ["<<<NEVER_MATCH_STOP_987654>>>"]
            elif name == "host_stop_hit":
                body["messages"] = [{"role": "user", "content": f"Session {nonce}. {STOP_HIT_PROMPT}"}]
                body["max_tokens"] = 1024
                body["reasoning_effort"] = "low"
                body["stop"] = ["5."]
            elif name == "strict_json":
                body["messages"] = [{"role": "user", "content": f"Session {nonce}. {JSON_PROMPT}"}]
                body["max_tokens"] = 2048
                body["reasoning_effort"] = "low"
                body["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {"name": "rollout_plan", "strict": True, "schema": JSON_SCHEMA},
                }

            before = scrape_counters(base)
            obs = stream_chat(base, body)
            after = scrape_counters(base)
            spec = safe_spec_delta(before, after)

            valid = True
            validation_error = None
            try:
                if name == "host_stop_hit":
                    if "5." in obs["content"]:
                        raise ValueError("stop sequence '5.' leaked into emitted content")
                    if obs["finish_reason"] != "stop":
                        raise ValueError(f"expected finish_reason='stop', got {obs['finish_reason']!r}")
                elif name == "strict_json":
                    parsed = json.loads(obs["content"])
                    validate_strict_json(parsed)
                elif name in ("unconstrained", "host_stop_nohit"):
                    if obs["completion_tokens"] < args.decode_tokens // 2:
                        raise ValueError(f"unexpectedly short decode: {obs['completion_tokens']}")
            except Exception as exc:
                valid = False
                validation_error = repr(exc)

            row = {k: v for k, v in obs.items() if k != "content"}
            row.update(rep=rep, valid=valid, validation_error=validation_error, spec=spec)
            results[name].append(row)
            print(json.dumps({"case": name, "rep": rep, "decode_tok_s": row["decode_tok_s"],
                              "completion_tokens": row["completion_tokens"],
                              "acceptance_length": spec.get("acceptance_length"),
                              "valid": valid}), flush=True)

    summary = {name: summarize_case(rows) for name, rows in results.items()}
    report = {
        "schema": 1,
        "label": args.label,
        "model": args.model,
        "reps": args.reps,
        "decode_tokens": args.decode_tokens,
        "seed": args.seed,
        "summary": summary,
        "cases": results,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"summary": summary}, indent=2), flush=True)
    return 0 if all(s["all_valid"] for s in summary.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
