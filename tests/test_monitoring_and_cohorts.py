"""Unit tests for per-position spec metrics, agent-cohort harness, and Prometheus alert rules."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import re
import sys
import tempfile
import threading
import unittest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

import flare_agent_cohort_bench as cohort
from spec_metrics import parse_per_position, per_position_delta

# Authoritative Flare 571a4471 Prometheus metric names verified from helios/flare-cli source.
KNOWN_FLARE_METRICS = {
    "flare_accepted_draft_tokens_total",
    "flare_active_requests",
    "flare_draft_request_rounds_total",
    "flare_free_kv_pages",
    "flare_host_cache_bytes_in_total",
    "flare_host_cache_bytes_out_total",
    "flare_host_cache_disk_bytes",
    "flare_host_cache_disk_records",
    "flare_host_cache_dropped_total",
    "flare_host_cache_fetch_failed_total",
    "flare_host_cache_hits_total",
    "flare_host_cache_lookups_total",
    "flare_host_cache_reused_tokens_total",
    "flare_host_cache_store_failed_total",
    "flare_host_cache_stored_total",
    "flare_kv_codec_active",
    "flare_kv_codec_verification_failures_total",
    "flare_kv_page_tokens",
    "flare_speculative_drafts_total",
    "flare_speculative_emitted_tokens_total",
    "flare_speculative_gpu_nanoseconds_total",
    "flare_speculative_offered_drafts_total",
    "flare_speculative_rounds_total",
    "flare_total_kv_pages",
    "flare_total_kv_tokens",
    "flare_verification_draft_tokens_total",
    "flare_verification_request_rounds_total",
}


class PerPositionSpecMetricsTests(unittest.TestCase):
    def test_parse_and_delta_per_position(self):
        before_raw = "\n".join([
            'flare_speculative_drafts_total{depth="1",source="mtp",outcome="offered"} 100',
            'flare_speculative_drafts_total{depth="1",source="mtp",outcome="accepted"} 80',
            'flare_speculative_drafts_total{depth="2",source="mtp",outcome="offered"} 100',
            'flare_speculative_drafts_total{depth="2",source="mtp",outcome="accepted"} 60',
            'flare_speculative_drafts_total{depth="3",source="mtp",outcome="offered"} 100',
            'flare_speculative_drafts_total{depth="3",source="mtp",outcome="accepted"} 40',
        ])
        after_raw = "\n".join([
            'flare_speculative_drafts_total{depth="1",source="mtp",outcome="offered"} 150',
            'flare_speculative_drafts_total{depth="1",source="mtp",outcome="accepted"} 122',
            'flare_speculative_drafts_total{depth="2",source="mtp",outcome="offered"} 150',
            'flare_speculative_drafts_total{depth="2",source="mtp",outcome="accepted"} 94',
            'flare_speculative_drafts_total{depth="3",source="mtp",outcome="offered"} 150',
            'flare_speculative_drafts_total{depth="3",source="mtp",outcome="accepted"} 64',
        ])
        delta = per_position_delta(parse_per_position(before_raw), parse_per_position(after_raw))
        self.assertEqual(list(delta.keys()), ["1", "2", "3"])
        self.assertAlmostEqual(delta["1"]["accept_rate"], 42 / 50)
        self.assertAlmostEqual(delta["2"]["accept_rate"], 34 / 50)
        self.assertAlmostEqual(delta["3"]["accept_rate"], 24 / 50)

    def test_rejects_negative_or_impossible_per_position_delta(self):
        b = parse_per_position('flare_speculative_drafts_total{depth="1",source="mtp",outcome="offered"} 10\n'
                               'flare_speculative_drafts_total{depth="1",source="mtp",outcome="accepted"} 5\n')
        a = parse_per_position('flare_speculative_drafts_total{depth="1",source="mtp",outcome="offered"} 12\n'
                               'flare_speculative_drafts_total{depth="1",source="mtp",outcome="accepted"} 9\n')
        with self.assertRaisesRegex(ValueError, "accepted exceeds offered"):
            per_position_delta(b, a)


class AgentCohortHarnessHttpFixtureTests(unittest.TestCase):
    def test_end_to_end_run_and_compare_against_local_http_fixture(self):
        state = {"calls": 0}

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                if self.path != "/metrics":
                    self.send_response(404)
                    self.end_headers()
                    return
                n = state["calls"]
                body = "\n".join([
                    f"flare_accepted_draft_tokens_total {n * 18}",
                    f"flare_verification_draft_tokens_total {n * 30}",
                    f"flare_draft_request_rounds_total {n * 10}",
                    f"flare_verification_request_rounds_total {n * 10}",
                    f'flare_speculative_drafts_total{{depth="1",source="mtp",outcome="offered"}} {n * 10}',
                    f'flare_speculative_drafts_total{{depth="1",source="mtp",outcome="accepted"}} {n * 8}',
                    f'flare_speculative_drafts_total{{depth="2",source="mtp",outcome="offered"}} {n * 10}',
                    f'flare_speculative_drafts_total{{depth="2",source="mtp",outcome="accepted"}} {n * 6}',
                    f'flare_speculative_drafts_total{{depth="3",source="mtp",outcome="offered"}} {n * 10}',
                    f'flare_speculative_drafts_total{{depth="3",source="mtp",outcome="accepted"}} {n * 4}',
                ]).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length))
                state["calls"] += 1
                msgs = payload["messages"]
                is_followup = len(msgs) > 2
                prompt_tokens = 2000 + len(msgs) * 40
                cached_tokens = 2000 if is_followup else 0
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                events = [
                    {"choices": [{"index": 0, "delta": {"content": "Status "}}]},
                    {"choices": [{"index": 0, "delta": {"content": "ok."}}]},
                    {
                        "choices": [],
                        "usage": {
                            "prompt_tokens": prompt_tokens,
                            "completion_tokens": 2,
                            "prompt_tokens_details": {"cached_tokens": cached_tokens},
                        },
                    },
                ]
                for ev in events:
                    self.wfile.write(f"data: {json.dumps(ev)}\n\n".encode())
                self.wfile.write(b"data: [DONE]\n\n")

        server = HTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                out_a = Path(tmp) / "a.json"
                out_b = Path(tmp) / "b.json"
                out_cmp = Path(tmp) / "cmp.json"
                base_url = f"http://127.0.0.1:{port}"
                rc_a = cohort.main([
                    "run", "--base", base_url, "--label", "arm-a",
                    "--conversations", "2", "--rounds", "2", "--prefix-words", "64",
                    "--one-offs-per-turn", "1", "--max-tokens", "16", "--out", str(out_a),
                ])
                rc_b = cohort.main([
                    "run", "--base", base_url, "--label", "arm-b",
                    "--conversations", "2", "--rounds", "2", "--prefix-words", "64",
                    "--one-offs-per-turn", "1", "--max-tokens", "16", "--out", str(out_b),
                ])
                rc_cmp = cohort.main([
                    "compare", "--baseline", str(out_a), "--candidate", str(out_b), "--out", str(out_cmp),
                ])
                self.assertEqual((rc_a, rc_b, rc_cmp), (0, 0, 0))
                rep = json.loads(out_a.read_text())
                self.assertEqual(rep["summary"]["total_requests"], 8)
                self.assertEqual(rep["summary"]["followup_requests"], 2)
                self.assertGreater(rep["summary"]["followup_cache_hit_fraction"], 0.85)
                self.assertAlmostEqual(rep["per_position_acceptance"]["1"]["accept_rate"], 0.8)
                self.assertAlmostEqual(rep["per_position_acceptance"]["3"]["accept_rate"], 0.4)
                cmp = json.loads(out_cmp.read_text())
                self.assertEqual(cmp["reply_exact_matches"], 8)
                self.assertEqual(cmp["rebuilt_tokens_delta"], 0)
        finally:
            server.shutdown()
            server.server_close()


class PrometheusAlertMetricTests(unittest.TestCase):
    def test_every_alert_references_only_known_flare_metrics(self):
        text = (REPO / "monitoring/flare-alerts.yml").read_text()
        alerts = re.findall(r"-\s+alert:\s+(\S+)", text)
        self.assertGreaterEqual(len(alerts), 5)
        # Extract only PromQL expr blocks (excluding group names and annotations).
        expr_lines = []
        in_expr = False
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("expr:"):
                rest = stripped[5:].strip()
                if rest == "|":
                    in_expr = True
                else:
                    expr_lines.append(rest)
                    in_expr = False
            elif in_expr:
                if line.startswith("        ") and not stripped.startswith(("for:", "labels:", "annotations:")):
                    expr_lines.append(stripped)
                else:
                    in_expr = False
        referenced = set(re.findall(r"\bflare_[a-z0-9_]+\b", "\n".join(expr_lines)))
        self.assertGreaterEqual(len(referenced), 6)
        unknown = referenced - KNOWN_FLARE_METRICS
        self.assertEqual(unknown, set(), f"unknown Flare metrics in flare-alerts.yml: {sorted(unknown)}")


if __name__ == "__main__":
    unittest.main()
