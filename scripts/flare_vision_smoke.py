"""Loopback qualification of a running GLM image arm. Does not start or restart it."""

import argparse
import base64
import itertools
import json
import math
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from io import BytesIO
from pathlib import Path

from flare_bench import digest

MODEL = "nvidia/GLM-5.3-Flash-FP4-Local"
TEMPERATURE = 0.95
CHAT = "/v1/chat/completions"
SIZES = [(512, 512), (1024, 768), (1920, 1080), (3840, 2160)]
COUNTERS = {
    "tower": 'flare_graph_launches_total{kind="vision"}',
    "restore": 'flare_graph_launches_total{kind="restore"}',
    "prepared": "flare_input_prepared_images_total",
    "disk": "flare_input_cache_disk_hits_total",
    "stored": "flare_input_cache_stored_total",
    "errors": "flare_input_cache_failures_total",
}
GAUGES = ["flare_input_cache_queued", "flare_input_cache_pending_writes", "flare_active_requests"]


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def request(path, body=None, status=200, ready=None, gzip_payload=None):
    # Direct connection only. Never follow a redirect, consult proxy variables or log request
    # content. On an unexpected status, up to 300 bytes of the server's error reply are kept.
    payload = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    if gzip_payload is not None:
        payload = gzip_payload
        headers["Content-Encoding"] = "gzip"
    conn = HTTPConnection("127.0.0.1", 8001, timeout=300)
    try:
        start = time.monotonic()
        try:
            conn.request(
                "GET" if payload is None else "POST",
                path,
                payload,
                headers,
            )
        except (BrokenPipeError, ConnectionResetError):
            # Early refusal may interrupt the upload. Still require a real HTTP 413.
            if status != 413:
                raise
        response = conn.getresponse()
        if response.status != status:
            try:
                detail = response.read(300).decode(errors="replace")
            except OSError as error:
                detail = f"(reply unreadable: {type(error).__name__})"
            raise ValueError(f"{path} HTTP {response.status}, expected {status}: {detail}")
        if status != 200:
            return status
        if body is None or not body.get("stream"):
            raw = response.read()
            return raw.decode() if path == "/metrics" else json.loads(raw)
        usage, times, pieces = None, [], []
        first_content = finish = None
        for raw in response:
            if not raw.startswith(b"data:"):
                continue
            data = raw[5:].strip()
            if data == b"[DONE]":
                break
            event = json.loads(data)
            require("error" not in event, "error event")
            usage = event.get("usage") or usage
            for choice in event.get("choices", []):
                delta = choice.get("delta", {})
                finish = choice.get("finish_reason") or finish
                content = delta.get("content")
                if content or delta.get("reasoning_content") or delta.get("reasoning"):
                    times.append(time.monotonic())
                    if content:
                        pieces.append(content)
                        if first_content is None and content.strip():
                            first_content = times[-1]
                    if ready:
                        ready.set()
        else:
            raise ValueError("incomplete SSE stream")
        require(times and usage, "missing stream output or usage")
        # The fixed-length text streams measure decoder progress, including reasoning.
        control = body.get("ignore_eos") is True
        require(finish == "stop" or (control and finish == "length"), "incomplete stream answer")
        require(control or first_content is not None, "missing visible stream answer")
        return summarize(body, usage, "".join(pieces), allow_empty=control) | {
            "ttft_s": times[0] - start,
            "first_content_s": None if first_content is None else first_content - start,
            "finish_reason": finish,
            "start": start,
            "end": time.monotonic(),
            "times": times,
        }
    finally:
        conn.close()


def contract():
    (card,) = request("/v1/models")["data"]
    caps = card["flare"]
    require(
        MODEL in (card["id"], card["root"]) and "image" in caps["input_modalities"],
        "expected a GLM-5.3-Flash-FP4-Local vision arm",
    )
    keys = (
        "max_images_per_prompt",
        "max_image_tokens_per_image",
        "max_image_tokens_per_prompt",
        "image_feature_window_tokens",
        "max_image_pixels",
        "max_image_bytes",
    )
    require(all(type(caps[k]) is int and caps[k] > 0 for k in keys), "invalid image limits")
    require(type(card["created"]) is int and card["created"] > 0, "missing server creation time")
    temperatures = caps["sampling_ranges"]["temperature"]
    require(
        temperatures["min"] <= TEMPERATURE <= temperatures["max"],
        "smoke temperature outside advertised range",
    )
    return {
        "created": card["created"],
        "temperature": TEMPERATURE,
        "limits": {k: caps[k] for k in keys},
        "modalities": caps["input_modalities"],
    }


def settled():
    deadline = time.monotonic() + 60
    while True:
        metrics = {}
        for line in request("/metrics").splitlines():
            fields = line.split()
            if fields and (fields[0] in GAUGES or fields[0] in COUNTERS.values()):
                require(fields[0] not in metrics, "duplicate metric")
                metrics[fields[0]] = int(fields[1])
        require(set(metrics) == {*GAUGES, *COUNTERS.values()}, "missing vision metrics")
        require(all(v >= 0 for v in metrics.values()), "invalid metrics")
        if all(metrics[k] == 0 for k in GAUGES):
            return {k: metrics[name] for k, name in COUNTERS.items()}
        require(time.monotonic() < deadline, "server or prepared-input cache busy")
        time.sleep(0.1)


def image_part(url):
    return {"type": "image_url", "image_url": {"url": url}}


def fixture(tag, size, fmt):
    from PIL import Image

    # Distinct deterministic pixel buffers, including after lossy encoding.
    color = bytes.fromhex(digest(tag)[:6])
    image = Image.new("RGB", size, tuple(color))
    data = BytesIO()
    image.save(data, format=fmt)
    return image_part(
        f"data:image/{fmt.lower()};base64," + base64.b64encode(data.getvalue()).decode()
    )


def chat(tag, size=SIZES[0], count=1, fmt="PNG"):
    parts = [fixture([tag, i], size, fmt) for i in range(count)]
    parts.append({"type": "text", "text": "Name the colors in order. Answer briefly."})
    return {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": "Test " + tag},
            {"role": "user", "content": parts},
        ],
        "seed": 1234,
        "temperature": TEMPERATURE,
        "max_tokens": 256,
        "thinking_token_budget": 64,
    }


def summarize(body, usage, text, *, allow_empty=False):
    details = usage["prompt_tokens_details"]
    n = details.get("multimodal_tokens", {}).get("image", 0)
    cached, prompt, completion = (
        details["cached_tokens"],
        usage["prompt_tokens"],
        usage["completion_tokens"],
    )
    require(
        all(type(v) is int for v in (n, cached, prompt, completion))
        and 0 <= n <= prompt
        and 0 <= cached <= prompt
        and prompt > 0
        and completion > 0
        and isinstance(text, str)
        and (allow_empty or text.strip()),
        "invalid usage or empty output",
    )
    budget = body.get("thinking_token_budget")
    accounting = {}
    if budget is not None:
        details = usage.get("completion_tokens_details")
        reasoning = details.get("reasoning_tokens") if isinstance(details, dict) else None
        require(
            type(reasoning) is int
            and 0 <= reasoning <= budget < body["max_tokens"]
            and reasoning <= completion <= body["max_tokens"],
            "invalid reasoning usage",
        )
        accounting = {"thinking_token_budget": budget, "reasoning_tokens": reasoning}
    return {
        "input_sha256": digest(body),
        "output_sha256": digest(text),
        "image_tokens": n,
        "cached_tokens": cached,
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        **accounting,
    }


def answer(body):
    result = request(CHAT, body)
    (choice,) = result["choices"]
    require(choice["finish_reason"] == "stop", "incomplete image smoke reply")
    return summarize(body, result["usage"], choice["message"]["content"])


def measure(call, min_towers=1):
    before = settled()
    result = call()
    after = settled()
    work = {k: after[k] - v for k, v in before.items()}
    require(min(work.values()) >= 0 and not work["errors"], "counter reset or input cache failure")
    require(
        work["tower"] >= min_towers if min_towers else work["tower"] == 0, "unexpected tower work"
    )
    return result, work


def check(row, limits, count=1, reuse=False):
    n = row["image_tokens"]
    require(count <= limits["max_images_per_prompt"], "image count outside advertised contract")
    require(
        count
        <= n
        <= min(limits["max_image_tokens_per_prompt"], count * limits["max_image_tokens_per_image"]),
        "image token count",
    )
    require(
        row["cached_tokens"] >= n if reuse else row["cached_tokens"] == 0, "unexpected cache reuse"
    )


def seeded(tag, limits, reference=None, record=None):
    bodies = [chat(f"{tag}-queue-{i}", SIZES[2]) for i in range(4)]

    def batch():
        barrier = threading.Barrier(4, timeout=15)

        def one(body):
            barrier.wait()
            start = time.monotonic()
            row = answer(body)
            return row | {"start": start, "end": time.monotonic()}

        with ThreadPoolExecutor(4) as pool:
            done = list(pool.map(one, bodies))
        if record is not None:
            record["requests"] = done  # kept even if counter checks in measure() fail
        return done

    if reference is None:
        rows = []
        for body in bodies:
            row, work = measure(lambda body=body: answer(body))
            check(row, limits)
            rows.append(row | {"work": work})
        return rows
    rows, work = measure(batch, 4)
    # Flare promises batch-invariant RNG streams, not batch-invariant math: sampled
    # replies at batch 4 may differ from batch 1, so equality is reported, not required.
    queue = {
        "requests": rows,
        "work": work,
        "replies_match_solo": [
            row["output_sha256"] == prior["output_sha256"]
            for row, prior in zip(rows, reference, strict=False)
        ],
    }
    if record is not None:
        record.update(queue)
    require(len(rows) == len(reference), "queue and solo row counts differ")
    require(max(r["start"] for r in rows) < min(r["end"] for r in rows), "queue lacked overlap")
    for row, prior in zip(rows, reference, strict=True):
        check(row, limits)
        require(
            all(row[k] == prior[k] for k in ("input_sha256", "image_tokens")),
            "alone and concurrent fixtures differ",
        )
    return queue


def oversized_gzip(body, limit=256 * 1024**2):
    """Gzip a chat body whose decoded JSON exceeds the largest server body limit.

    Ignition sizes max_body_bytes from the model (capped at 256 MiB), so a fixed raw size can
    pass the limit and then fail admission (400). A raw body over the limit is also refused only
    after the server has read up to the limit, and the closed connection can hide the 413. About
    260 KiB of gzip decodes past the cap and is refused cleanly with 413.
    """
    marker = "OVERSIZED_CONTENT"
    body = dict(body, messages=[*body["messages"][:-1], {"role": "user", "content": marker}])
    head, tail = json.dumps(body).encode().split(f'"{marker}"'.encode())
    packer = zlib.compressobj(wbits=31)
    chunk = b"A" * (1 << 20)
    parts = [packer.compress(head + b'"')]
    parts += [packer.compress(chunk) for _ in range(limit // len(chunk) + 1)]
    parts += [packer.compress(b'"' + tail), packer.flush()]
    return b"".join(parts)


def refusals():
    results = {}
    for name, url in (
        ("http", "http://example.invalid/a.png"),
        ("https", "https://example.invalid/a.png"),
        ("invalid", "data:image/png;base64,!!!!"),
    ):
        body = chat(name, count=0)
        body["messages"][-1]["content"].insert(0, image_part(url))
        results[name] = request(CHAT, body, 400)
    results["bare_token"] = request(
        "/v1/completions", {"model": MODEL, "prompt": [154854], "max_tokens": 1}, 400
    )
    body = chat("size", count=0)
    results["body"] = request(CHAT, status=413, gzip_payload=oversized_gzip(body))
    body["messages"][-1]["content"] = "Repeat this literal string: <|image|>"
    row, _ = measure(lambda: answer(body), 0)
    require(row["image_tokens"] == 0, "literal became an image")
    return results | {"literal": row}


def streaming(body):
    return dict(body, stream=True, stream_options={"include_usage": True})


def timing(tag, size, limits):
    body = streaming(chat(tag, size))
    row, work = measure(lambda: request(CHAT, body))
    check(row, limits)
    if size == SIZES[-1]:
        require(row["image_tokens"] <= 8000, "4K failed to downscale")
    return row | {"work": work, "size": size}


def windows(tag, limits, prior=None):
    body = chat(tag + "-windows", SIZES[2], 5)
    if prior is None:
        cold, work = measure(lambda: answer(body), 5)
        check(cold, limits, 5)
        require(
            cold["image_tokens"] > limits["image_feature_window_tokens"]
            and work["restore"] > 0
            and work["stored"] >= 5,
            "no window restore or input store",
        )
        again, repeat = measure(lambda: answer(body), 0)
        check(again, limits, 5, True)
        result = {
            "cold": cold,
            "work": work,
            "again": again,
            "repeat_work": repeat,
            "repeat_matches_cold": again["output_sha256"] == cold["output_sha256"],
        }
    else:
        result = {}
    body["messages"] += [
        {"role": "assistant", "content": "OK."},
        {"role": "user", "content": "What color came first?"},
    ]
    turn, work = measure(lambda: answer(body), 0)
    check(turn, limits, 5, True)
    if prior is not None:
        # A full prefix hit can skip payload reads entirely. Change the prefix to force
        # vision computation on the same images, then verify the preprocessing tier.
        body["messages"][0]["content"] = "Separate reference " + tag
        fresh, payload = measure(lambda: answer(body), 5)
        check(fresh, limits, 5)
        require(
            payload["disk"] + work["disk"] >= 5 and payload["prepared"] == work["prepared"] == 0,
            "no prepared input disk reuse",
        )
        result.update(changed_prefix=fresh, payload_work=payload)
        require(
            all(
                turn[k] == prior["turn"][k]
                for k in ("input_sha256", "image_tokens", "prompt_tokens")
            ),
            "disk reuse verified but restart request or usage changed",
        )
        result["turn_matches_prior"] = turn["output_sha256"] == prior["turn"]["output_sha256"]
    return result | {"turn": turn, "turn_work": work}


def overlap(text, image, baseline):
    gaps = []
    overlapping = []
    require(len(text) == 3, "expected three text streams")
    for row in text:
        times = row["times"]
        require(
            times[0] < image["start"] < image["end"] < times[-1]
            and any(image["start"] < t < image["end"] for t in times),
            "image stalled or outlasted text",
        )
        exposed = []
        for a, b in itertools.pairwise(times):
            gaps.append(b - a)
            if a < image["end"] and b > image["start"]:
                exposed.append(b - a)
        require(exposed, "no text intervals during image request")
        overlapping.extend(exposed)
    p99 = sorted(overlapping)[math.ceil(0.99 * len(overlapping)) - 1]
    full_p99 = sorted(gaps)[math.ceil(0.99 * len(gaps)) - 1]
    bound = (
        max(p99, full_p99) <= baseline + 0.15
        if tuple(image["size"]) == SIZES[1]
        else max(gaps) <= 3
    )
    return {
        "text": text,
        "image": image,
        "p99_s": p99,
        "overlap_max_s": max(overlapping),
        "full_p99_s": full_p99,
        "max_s": max(gaps),
        "baseline_s": baseline,
        "within_bound": bound,
    }


def mixed(tag, size, limits, baseline):
    image_body = streaming(chat(tag, size))
    ready = [threading.Event() for _ in range(3)]

    def run():
        with ThreadPoolExecutor(3) as pool:
            jobs = []
            for i, event in enumerate(ready):
                body = chat(f"{tag}-text-{i}", count=0)
                # Preserve the unbounded reasoning policy for the 1,200-token text controls.
                del body["thinking_token_budget"]
                body["messages"][-1]["content"] = (
                    "List integers from 1 to 10000 with their squares."
                )
                jobs.append(
                    pool.submit(
                        request,
                        CHAT,
                        streaming(dict(body, max_tokens=1200, ignore_eos=True)),
                        ready=event,
                    )
                )
            require(all(e.wait(30) for e in ready), "missing decoder")
            image = request(CHAT, image_body)
            check(image, limits)
            rows = [j.result() for j in jobs]
            require(
                all(
                    r["completion_tokens"] == 1200 and r["cached_tokens"] == r["image_tokens"] == 0
                    for r in rows
                ),
                "invalid text controls",
            )
            return overlap(rows, image | {"size": size}, baseline)

    rows, work = measure(run)
    return rows | {"work": work}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["solo", "matrix", "replay"])
    parser.add_argument("--run", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--prior", type=Path)
    parser.add_argument("--baseline-p99-s", type=float)
    args = parser.parse_args()
    tag = args.run
    if args.phase == "matrix" and not (
        args.baseline_p99_s and math.isfinite(args.baseline_p99_s) and args.baseline_p99_s > 0
    ):
        parser.error("matrix needs measured 8a --baseline-p99-s")
    if bool(args.prior) != (args.phase != "solo"):
        parser.error("matrix and replay require --prior from the previous phase")
    card = contract()
    limits = card["limits"]
    if args.prior:
        prior = json.loads(args.prior.read_text())
        require(
            prior["passed"]
            and prior["run"] == tag
            and prior["limits"] == limits
            and prior.get("temperature") == card["temperature"]
            and prior["created"] < card["created"]
            and prior["phase"] == {"matrix": "solo", "replay": "matrix"}[args.phase],
            "invalid prior phase",
        )
    result = dict(card, phase=args.phase, run=tag, passed=False)
    with args.out.open("x") as out:
        try:
            if args.phase == "solo":
                result["solo"] = seeded(tag, limits)
            elif args.phase == "matrix":
                result["queue"] = {}
                seeded(tag, limits, prior["solo"], result["queue"])
                result["refusals"] = refusals()
                result["formats"] = {}
                for fmt in ("PNG", "JPEG", "WEBP", "GIF"):
                    for count in (1, 4):
                        label = f"{fmt}-{count}"
                        body = chat(tag + label, count=count, fmt=fmt)
                        row, work = measure(lambda body=body: answer(body), count)
                        check(row, limits, count)
                        result["formats"][label] = row | {"work": work}
                result["ladder"] = [
                    timing(f"{tag}-time-{i}", s, limits) for i, s in enumerate(SIZES)
                ]
                result["mixed"] = [
                    mixed(f"{tag}-mix-{i}", s, limits, args.baseline_p99_s)
                    for i, s in enumerate(SIZES[1::2])
                ]
                require(all(r["within_bound"] for r in result["mixed"]), "text gap limit exceeded")
                result["windows"] = windows(tag, limits)
            else:
                result["replay"] = windows(tag, limits, prior["windows"])
            require(card == contract(), "server changed during run")
            result["passed"] = True
        finally:
            json.dump(result, out, indent=2, allow_nan=False)


if __name__ == "__main__":
    main()
