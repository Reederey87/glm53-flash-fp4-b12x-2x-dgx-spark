"""Check Flare's external route from another tailnet device. No model output is saved."""

import argparse
import http.client
import json
import subprocess
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from ipaddress import IPv4Address, IPv4Network

TAILNET = IPv4Network("100.64.0.0/10")
MODEL = "nvidia/GLM-5.3-Flash-FP4-Local"


def peer_address(head, cli):
    client = subprocess.check_output([cli, "ip", "-4"], timeout=10, text=True).strip()
    if IPv4Address(client) not in TAILNET or IPv4Address(head) not in TAILNET or client == head:
        raise ValueError("Run on a distinct Tailscale IPv4 peer")
    return client


@contextmanager
def request(head, client, path, body=None):
    # Direct IPv4 only. Ignore environment proxies and don't follow redirects.
    conn = http.client.HTTPConnection(head, 8000, timeout=45, source_address=(client, 0))
    try:
        conn.connect()
        if conn.sock.getsockname()[0] != client or conn.sock.getpeername()[0] != head:
            raise ValueError("Unexpected source or destination address")
        if body is None:
            conn.request("GET", path)
        else:
            conn.request("POST", path, json.dumps(body), {"Content-Type": "application/json"})
        with conn.getresponse() as response:
            yield response
    finally:
        conn.close()


def read_ok(response, limit):
    if response.status != 200:
        raise ValueError(f"Expected HTTP 200, received {response.status}")
    data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Response too large")
    return data


def check_stream(response):
    if response.status != 200 or response.headers.get_content_type() != "text/event-stream":
        raise ValueError(f"Expected an event stream, received HTTP {response.status}")
    start = time.monotonic()
    events, total, first, finished = 0, 0, None, False
    while line := response.readline(65537):
        total += len(line)
        if len(line) > 65536 or total > 2**20 or time.monotonic() - start > 90:
            raise ValueError("Stream exceeded probe limits")
        if not line.startswith(b"data:"):
            continue
        data = line[5:].strip()
        if data == b"[DONE]":
            if finished and events:
                return {
                    "content_events": events,
                    "first_content_s": first,
                    "finish": "stop",
                    "done": True,
                }
            break
        chunk = json.loads(data)
        if "error" in chunk:
            raise ValueError("Server reported an error in the stream")
        for choice in chunk["choices"]:
            if finished:
                raise ValueError("Unexpected data after stop")
            if choice.get("delta", {}).get("content"):
                if first is None:
                    first = time.monotonic() - start
                events += 1
            if choice.get("finish_reason") is not None:
                if choice["finish_reason"] != "stop":
                    raise ValueError("Generation did not stop normally")
                finished = True
    raise ValueError("Missing answer, stop or [DONE]")


def probe(head, client):
    def health():
        with request(head, client, "/health") as response:
            body = json.loads(read_ok(response, 4096))
            if not isinstance(body, dict) or body.get("status") != "ok":
                raise ValueError("Flare is not awake")

    health()
    with request(head, client, "/metrics") as response:
        metrics = read_ok(response, 2**22)
        pools = [
            float(line.split()[1])
            for line in metrics.splitlines()
            if line.startswith(b"flare_total_kv_tokens ")
        ]
        if len(pools) != 1 or not pools[0].is_integer() or pools[0] <= 0:
            raise ValueError("Missing or invalid Flare pool gauge")
    # Both values are invalid in v0.7.4. A forwarded body fails validation before
    # changing admission. 400 and a missing route (404) do not prove closure.
    with request(head, client, "/v1/sleep", {"level": 0, "timeout_seconds": 0}) as response:
        denied = response.status
        if denied not in (401, 403):
            raise ValueError(f"Expected admin refusal, received HTTP {denied}")
    payload = {
        "model": MODEL,
        "stream": True,
        "reasoning_effort": "low",
        "messages": [{"role": "user", "content": "Count from one to ten in words."}],
        "max_tokens": 512,
        "temperature": 0,
    }
    with request(head, client, "/v1/chat/completions", payload) as response:
        stream = check_stream(response)
    health()
    return {
        "utc": datetime.now(UTC).isoformat(),
        "health_before_after": "ok",
        "distinct_tailnet_peer": True,
        "pool": int(pools[0]),
        "sleep_http": denied,
        "stream": stream,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--head", required=True, help="Head Tailscale IPv4")
    parser.add_argument("--tailscale", default="tailscale", help="Tailscale CLI executable")
    args = parser.parse_args()
    client = peer_address(args.head, args.tailscale)
    print(json.dumps(probe(args.head, client)))


if __name__ == "__main__":
    main()
