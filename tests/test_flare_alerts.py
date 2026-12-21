"""Fixtures for the watchdog notifier, prefix-store guard and shared TPS rule (P0-1, P0-2, P0-5)."""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

import flare_alerts as alerts
import flare_watchdog as watchdog

GIB = 2**30


class StoreAndNodeConditionTests(unittest.TestCase):
    def store_sample(self, used_gib):
        return {"rank": 0, "store": {"bytes": int(used_gib * GIB), "limit_bytes": 200 * GIB}}

    def test_store_thresholds_fire_at_70_and_85_percent(self):
        self.assertEqual(alerts.node_conditions(self.store_sample(139))[0], {})
        self.assertIn("prefix_store_70pct_rank0", alerts.node_conditions(self.store_sample(140))[0])
        found = alerts.node_conditions(self.store_sample(171))[0]
        self.assertIn("prefix_store_85pct_rank0", found)
        self.assertNotIn("prefix_store_70pct_rank0", found)

    def test_memory_floor_and_warning_are_separate(self):
        sample = {"rank": 1, "memory": {"MemFree_kb": 1572863, "MemAvailable_kb": 3 * 1024 * 1024}}
        self.assertEqual(set(alerts.node_conditions(sample)[0]), {"memfree_critical_rank1"})
        sample["memory"] = {"MemFree_kb": 3 * 1024 * 1024, "MemAvailable_kb": 2 * 1024 * 1024}
        self.assertEqual(set(alerts.node_conditions(sample)[0]), {"memavailable_low_rank1"})

    def test_rail_state_and_error_delta(self):
        sample = {"rank": 0, "rails": {
            "enp1s0f1np1": {"operstate": "up", "mtu": 9000, "error_delta": 0},
            "enP2p1s0f1np1": {"operstate": "down", "mtu": 1500, "error_delta": 3}}}
        conditions, events = alerts.node_conditions(sample)
        self.assertEqual(set(conditions), {"rail_down_enP2p1s0f1np1_rank0"})
        self.assertEqual(set(events), {"rail_errors_enP2p1s0f1np1_rank0"})

    def test_failure_counters_alert_on_growth_not_on_reset(self):
        name = "flare_host_cache_store_failed_total"
        self.assertEqual(alerts.counter_events({}, {name: 3}), {})
        self.assertEqual(alerts.counter_events({name: 3}, {name: 3}), {})
        self.assertIn(name, alerts.counter_events({name: 3}, {name: 4}))
        self.assertEqual(alerts.counter_events({name: 4}, {name: 0}), {})

    def test_release_relative_pool_warns_but_hard_floor_is_unchanged(self):
        self.assertIn("kv_pool_below_release", alerts.capacity_condition(6_000_000, 6_580_000))
        self.assertEqual(alerts.capacity_condition(6_400_000, 6_580_000), {})
        self.assertEqual(alerts.capacity_condition(6_000_000, None), {})


class LogScanTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.log = Path(tmp.name) / "serve-rank0.log"
        self.log.write_text("old: RoCE sequence space exhausted at 9\n" + "filler line\n" * 20)

    def test_first_scan_skips_history_then_counts_new_lines(self):
        counts, offset = alerts.scan_log(self.log, None)
        self.assertEqual(counts, {})
        with self.log.open("a") as handle:
            handle.write(
                "HOST_CACHE_STORE_SUBMIT_ERROR checkpoint=124 error=prefix record connection "
                "backlog is full; the peer is not keeping up\n"
                "RoCE collective on rank 0 timed out waiting for rank 1, HCA 0, at sequence 7; "
                "the transport is poisoned\n"
                "GLM argument requires a value tag\n"
                "ordinary line\n")
        counts, offset = alerts.scan_log(self.log, offset)
        self.assertEqual(counts, {"prefix_store_backlog": 1, "roce_fault": 1, "tool_call_abort": 1})
        self.assertEqual(alerts.scan_log(self.log, offset)[0], {})

    def test_truncation_restarts_from_the_top(self):
        # Rotation copytruncates at 100 MiB, so the regrown file is shorter than the offset.
        _, offset = alerts.scan_log(self.log, None)
        self.log.write_text("RDMA write to rank 1 failed: transport retry counter exceeded\n")
        counts, _ = alerts.scan_log(self.log, offset)
        self.assertEqual(counts, {"roce_fault": 1})


class NotifierTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name) / "alerts.json"
        self.sent = []

    def sender(self, url, title, body):
        self.sent.append(body)

    def tick(self, conditions, events=None, **kwargs):
        with patch("builtins.print"):
            return alerts.notify(self.state, conditions, events or {}, endpoint="https://x.invalid/t",
                                 sender=kwargs.pop("sender", self.sender), **kwargs)

    def test_failed_owner_gives_one_message_across_two_ticks(self):
        down = {"owner_not_active": "production owner is failed"}
        self.tick(down)
        self.tick(down)
        self.assertEqual(len(self.sent), 1)
        self.tick({})
        self.assertEqual(len(self.sent), 2)
        self.assertIn("CLEARED owner_not_active", self.sent[1])

    def test_events_are_one_shot(self):
        self.tick({}, {"roce_fault_rank1": "1 new log line(s)"})
        self.tick({})
        self.assertEqual(len(self.sent), 1)

    def test_failed_delivery_is_retried_next_tick(self):
        def broken(*_):
            raise OSError("offline")
        self.tick({"metrics_fetch_failed": "/metrics did not answer"}, sender=broken)
        self.tick({"metrics_fetch_failed": "/metrics did not answer"})
        self.assertEqual(len(self.sent), 1)
        self.assertIn("RAISED metrics_fetch_failed", self.sent[0])

    def test_no_endpoint_still_records_in_the_journal(self):
        with patch("builtins.print") as printed:
            alerts.notify(self.state, {"owner_not_active": "x"}, {}, endpoint=None)
        self.assertTrue(json.loads(printed.call_args.args[0])["alert"])


class WatchdogGatingTests(unittest.TestCase):
    """The notifier runs only when the owner is enabled and not in maintenance."""

    def run_main(self, root, *, owner, maintenance=False, enabled=True, healthy=False):
        if maintenance:
            (root / "local/production-maintenance").touch()
        notified = []
        enabled_rc = 0 if enabled else 1
        with (
            patch.object(watchdog, "_runtime_defaults",
                         return_value=(root, "worker", 8001, ("head", "worker"))),
            patch.object(watchdog.socket, "gethostname", return_value="head"),
            patch.object(watchdog, "state", return_value=owner),
            patch.object(watchdog.subprocess, "run",
                         return_value=watchdog.subprocess.CompletedProcess([], enabled_rc)),
            patch.object(watchdog.subprocess, "check_output", return_value="0"),
            patch.object(watchdog, "roce_report", return_value=[]),
            patch.object(watchdog, "ensure_proxy", return_value="active"),
            patch.object(watchdog, "flare_healthy", return_value=healthy),
            patch.object(watchdog, "command"),
            patch.object(watchdog.alerts, "notify", side_effect=lambda *a, **k: notified.append(a)),
            patch("builtins.print"),
        ):
            watchdog.main()
        return notified

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "local").mkdir()
        (self.root / "logs").mkdir()

    def test_failed_owner_raises_and_maintenance_does_not_notify(self):
        calls = self.run_main(self.root, owner="failed")
        self.assertIn("owner_not_active", calls[0][1])
        self.assertEqual(self.run_main(self.root, owner="failed", maintenance=True), [])
        self.assertEqual(self.run_main(self.root, owner="failed", enabled=False), [])

    def test_metrics_fetch_failure_is_a_condition(self):
        with patch.object(watchdog.urllib.request, "urlopen", side_effect=OSError("refused")):
            calls = self.run_main(self.root, owner="active", healthy=True)
        self.assertIn("metrics_fetch_failed", calls[0][1])


class SharedTpsDefinitionTests(unittest.TestCase):
    def test_alert_rule_is_generated_from_the_shared_definition(self):
        text = (REPO / "monitoring/flare-alerts.yml").read_text()
        block = text.split("- alert: FlareBatch1DecodeTpsDecay", 1)[1].split("        for:", 1)[0]
        expr = block.split("expr: |\n", 1)[1]
        normalized = "\n".join(line[10:] for line in expr.splitlines()) + "\n"
        self.assertEqual(normalized, alerts.tps_alert_expr())
        self.assertNotIn("width=", expr)

    def rule_decision(self, d_emit, d_ns, d_acc, d_rounds, seconds=300.0):
        """Evaluate the generated expression's three clauses on linear counters."""
        floor = float(re.search(r"\) < ([0-9.]+)", alerts.tps_alert_expr())[1])
        accept = float(re.search(r">= ([0-9.]+)\nand", alerts.tps_alert_expr())[1])
        rate_min = float(re.search(r"\[5m\]\)\) >= ([0-9.]+)\n$", alerts.tps_alert_expr())[1])
        tps = (d_emit / seconds) / max((d_ns / seconds) / 1e9, 0.001)
        accept_len = 1 + (d_acc / seconds) / max(d_rounds / seconds, 1e-9)
        return tps < floor and accept_len >= accept and d_emit / seconds >= rate_min

    def test_watchdog_and_rule_reach_the_same_decision(self):
        cases = [
            (3000, 100e9, 1900, 1000),   # 30 tok/s, accept 2.9: degraded
            (3500, 100e9, 1900, 1000),   # 35 tok/s: healthy
            (3000, 100e9, 1000, 1000),   # accept 2.0: filtered out
            (99, 10e9, 190, 100),        # too few tokens: no decision either way
        ]
        for d_emit, d_ns, d_acc, d_rounds in cases:
            prev = {"emitted": 0.0, "gpu_ns": 0.0, "accepted": 0.0, "drafts": 0.0}
            curr = {"emitted": d_emit, "gpu_ns": d_ns, "accepted": d_acc, "drafts": d_rounds}
            status = watchdog.evaluate_tps_degradation(prev, curr)
            watchdog_alerts = bool(status and status["degraded"])
            self.assertEqual(watchdog_alerts, self.rule_decision(d_emit, d_ns, d_acc, d_rounds),
                             (d_emit, d_ns, d_acc, d_rounds))


if __name__ == "__main__":
    unittest.main()
