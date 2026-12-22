"""Short chat arrivals during one long decode (Flare #1112): time to first output of each arrival.

Per rep: one cold long prompt first (so the large prefill graph has near-full samples, as in the
#1112 reproduction), then one long decode (ignore_eos), then ARRIVALS chat-shaped requests one at a
time while it decodes. Every prompt is unique, so nothing hits the prefix cache. Never decides
adoption: it writes the observations and a summary for the window's verdict.
"""
import argparse
import json
import math
import threading
import time
from pathlib import Path

from flare_bench import digest, prompt_ids, vocabulary
from flare_mixed_bench import observe


def token_table(tokenizer):
    """id -> token text, read once (the arrivals are timed)."""
    vocab = json.loads(Path(tokenizer).read_text())["model"]["vocab"]
    return {i: token for token, i in vocab.items()} if isinstance(vocab, dict) else {i: v[0] for i, v in enumerate(vocab)}


def words(table, ids):
    return " ".join(table[i][1:] for i in ids)


def during(arrival, deliveries):
    """The long decode was delivering when the arrival was sent and still after its first output."""
    first = arrival["start_s"] + arrival["ttft_s"]
    return any(t <= arrival["start_s"] for t in deliveries) and any(t > first for t in deliveries)


def percentile(values, p):
    return sorted(values)[math.ceil(len(values) * p) - 1]


def summarize(arrivals, limit_s):
    ttft = [row["ttft_s"] for row in arrivals]
    return {"arrivals": len(ttft), "ttft_p50_s": percentile(ttft, .5), "ttft_p99_s": percentile(ttft, .99),
            "ttft_max_s": max(ttft), "over_limit": sum(t > limit_s for t in ttft), "limit_s": limit_s,
            "all_during_decode": all(row["during_decode"] for row in arrivals)}


def decode(base, body, epoch, ready, result):
    """The long decode, on its own thread: any failure is kept for the caller, which invalidates the rep."""
    try:
        result["row"] = observe(base, "/v1/completions", body, epoch, ready=ready)
    except Exception as error:  # noqa: BLE001 - reported by the caller
        result["error"] = repr(error)
        ready.set()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True)
    parser.add_argument("--tokenizer", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--model", default="nvidia/GLM-5.3-Flash-FP4-Local")
    parser.add_argument("--seed", type=int, default=2026122201)
    parser.add_argument("--reps", type=int, default=2)
    parser.add_argument("--arrivals", type=int, default=30)
    parser.add_argument("--cold-tokens", type=int, default=31384)
    parser.add_argument("--decode-tokens", type=int, default=8192)
    parser.add_argument("--gap-s", type=float, default=1.0)
    parser.add_argument("--limit-s", type=float, default=2.0)
    args = parser.parse_args()
    vocab = vocabulary(args.tokenizer)
    table = token_table(args.tokenizer)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    with args.out.open("x") as output:
        def emit(row):
            output.write(json.dumps(row) + "\n")
            output.flush()

        emit({"manifest": {"schema": 1, "model": args.model, "seed": args.seed, "reps": args.reps, "arrivals": args.arrivals,
                           "cold_tokens": args.cold_tokens, "decode_tokens": args.decode_tokens,
                           "gap_s": args.gap_s, "limit_s": args.limit_s,
                           "arrival_shape": "chat: user ~700 words, assistant ~780 words, user ~4 words; max_tokens 8"}})
        epoch = time.monotonic()

        def body(seed, **extra):
            return {"model": args.model, "temperature": 1.0, "top_p": 0.95, "seed": seed, "stream": True,
                    "stream_options": {"include_usage": True}, "ignore_eos": True, **extra}

        for rep in range(args.reps):
            cold = body(args.seed, prompt=prompt_ids(vocab, args.cold_tokens, [args.seed, rep, "cold"]), max_tokens=1)
            emit({"kind": "cold", "rep": rep, **observe(args.base, "/v1/completions", cold, epoch)})
            long = body(args.seed + 1, prompt=prompt_ids(vocab, 512, [args.seed, rep, "decode"]),
                        max_tokens=args.decode_tokens)
            ready, result = threading.Event(), {}
            thread = threading.Thread(target=decode, args=(args.base, long, epoch, ready, result), daemon=True)
            thread.start()
            if not ready.wait(600) or "error" in result:
                raise RuntimeError(f"long decode did not start: {result.get('error')}")
            arrivals = []
            for i in range(args.arrivals):
                time.sleep(args.gap_s)
                key = [args.seed, rep, "arrival", i]
                messages = [
                    {"role": "user", "content": words(table, prompt_ids(vocab, 700, key + ["u"]))},
                    {"role": "assistant", "content": words(table, prompt_ids(vocab, 780, key + ["a"]))},
                    {"role": "user", "content": f"Summarize item {digest(key)[:12]}."}]
                row = observe(args.base, "/v1/chat/completions", body(args.seed + 2, messages=messages, max_tokens=8), epoch)
                row.update(kind="arrival", rep=rep, index=i)
                arrivals.append(row)
            thread.join()
            if "error" in result:
                raise RuntimeError(f"long decode failed: {result['error']}")
            decode_row = result["row"]
            for row in arrivals:  # judged against the decode's own delivery times, not thread liveness
                row["during_decode"] = during(row, decode_row["delivery_times_s"])
                emit(row)
            # The decode's delivery times stay in the receipt: the verdict recomputes every overlap from them.
            emit({"kind": "decode", "rep": rep, **decode_row})
            rows += arrivals
            print(json.dumps({"rep": rep, **summarize(arrivals, args.limit_s)}), flush=True)
        summary = summarize(rows, args.limit_s)
        emit({"summary": summary})
        print(json.dumps({"summary": summary}), flush=True)


if __name__ == "__main__":
    main()
