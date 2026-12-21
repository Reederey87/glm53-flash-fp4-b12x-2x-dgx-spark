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

    def test_journal_line_is_written_before_the_push(self):
        order = []
        with patch("builtins.print", side_effect=lambda *a, **k: order.append("journal")):
            alerts.notify(self.state, {"x": "y"}, {}, endpoint="https://x.invalid/t",
                          sender=lambda *a: order.append("push"))
        self.assertEqual(order, ["journal", "push"])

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


class CouncilRoundOneTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "local").mkdir()

    def conditions(self, **kwargs):
        args = dict(owner="active", action="healthy", healthy=True, scrape="", roce=[],
                    tps_status=None, directory=self.root, root=self.root)
        args.update(kwargs)
        return watchdog.watch_conditions(**args)

    def test_budget_dispatch_and_tps_hold(self):
        found, events = self.conditions(action="budget_exhausted", dispatch="watchdog dispatched try-restart")
        self.assertIn("restart_budget_exhausted", found)
        self.assertIn("restart_dispatched", events)
        degraded = {"degraded": True, "batch1_gpu_tok_s": 30.0, "threshold_tok_s": 32.0}
        self.assertIn("decode_tps_degraded", self.conditions(tps_status=degraded)[0])
        self.assertIn("decode_tps_degraded", self.conditions(tps_status=None)[0])  # idle tick holds
        healthy = {"degraded": False, "batch1_gpu_tok_s": 39.0, "threshold_tok_s": 32.0}
        self.assertNotIn("decode_tps_degraded", self.conditions(tps_status=healthy)[0])

    def test_failed_probe_keeps_that_ranks_raised_conditions(self):
        alerts.write_json(self.root / "alerts.json", {"announced": {
            "memavailable_low_rank1": "x", "memavailable_low_rank0": "y"}})
        found, _ = self.conditions(roce=[{"rank": 1, "scan_error": True}])
        self.assertIn("memavailable_low_rank1", found)
        self.assertNotIn("memavailable_low_rank0", found)

    def test_sticky_sequence_flag_is_not_a_condition(self):
        found, _ = self.conditions(roce=[{"rank": 0, "severity": "CRITICAL", "memory": {}}])
        self.assertEqual(found, {})

    def test_labelled_failure_counters_are_summed(self):
        scrape = ('flare_kv_codec_failed_windows_total{placement="cpu"} 2\n'
                  'flare_kv_codec_failed_windows_total{placement="gpu"} 1\n'
                  'flare_host_cache_lookup_outcomes_total{reason="no match"} 5\n')
        values = alerts.scrape_values(scrape, {"flare_kv_codec_failed_windows_total",
                                               "flare_host_cache_lookup_outcomes_total"})
        self.assertEqual(values["flare_kv_codec_failed_windows_total"], 3.0)
        self.assertEqual(values["flare_host_cache_lookup_outcomes_total"], 5.0)

    def test_malformed_capacity_baseline_never_raises(self):
        for bad in ("6580000", 6.58e6, True, -1, None):
            self.assertEqual(alerts.capacity_condition(6_000_000, bad), {})

    def test_drain_lines_are_classified(self):
        log = self.root / "serve-rank0.log"
        log.write_text("x\n")
        _, offset = alerts.scan_log(log, None)
        with log.open("a") as handle:
            handle.write("host prefix record service did not drain: prefix record connection closed\n"
                         "native replay did not drain: boom\n"
                         "partial line without newline: backlog is full")
        counts, offset = alerts.scan_log(log, offset)
        self.assertEqual(counts, {"prefix_store_backlog": 1, "drain_failure": 1})
        with log.open("a") as handle:
            handle.write("\n")
        self.assertEqual(alerts.scan_log(log, offset)[0], {"prefix_store_backlog": 1})

    def test_missing_rail_and_failed_ip_are_reported(self):
        sysfs = self.root / "net"
        for name in ("rail0", "rail1"):
            (sysfs / name / "statistics").mkdir(parents=True)
            (sysfs / name / "operstate").write_text("up\n")
            (sysfs / name / "mtu").write_text("9000\n")
            (sysfs / name / "carrier_changes").write_text("1\n")
            for c in ("rx_errors", "tx_errors", "rx_dropped", "tx_dropped"):
                (sysfs / name / "statistics" / c).write_text("0\n")
        out = ("4: rail0    inet 192.168.177.10/24 brd x\n"
               "6: rail1    inet 192.168.178.10/24 brd x\n")
        done = alerts.subprocess.CompletedProcess([], 0, out, "")
        with patch.object(alerts.subprocess, "run", return_value=done):
            self.assertEqual(set(alerts.rails(sysfs=sysfs)), {"rail0", "rail1"})
            only_one = alerts.subprocess.CompletedProcess([], 0, out.splitlines()[0], "")
        with patch.object(alerts.subprocess, "run", return_value=only_one):
            rows = alerts.rails(known={"rail0", "rail1"}, sysfs=sysfs)  # address gone, rail kept
        self.assertEqual(set(rows), {"rail0", "rail1"})
        (sysfs / "rail1" / "operstate").write_text("down\n")
        with patch.object(alerts.subprocess, "run", return_value=only_one):
            rows = alerts.rails(known={"rail0", "rail1"}, sysfs=sysfs)
        self.assertIn("rail_down_rail1_rank0", alerts.node_conditions({"rank": 0, "rails": rows})[0])
        with patch.object(alerts.subprocess, "run", return_value=only_one), \
             self.assertRaises(ValueError):
            alerts.rails(sysfs=sysfs)  # first sight of only one rail
        failing = alerts.subprocess.CalledProcessError(1, ["ip"])
        with patch.object(alerts.subprocess, "run", side_effect=failing), \
             self.assertRaises(alerts.subprocess.CalledProcessError):
            alerts.rails(sysfs=sysfs)

    def test_vanished_device_and_lost_address_raise_rail_down(self):
        sysfs = self.root / "net"
        (sysfs / "rail0" / "statistics").mkdir(parents=True)
        (sysfs / "rail0" / "operstate").write_text("up\n")
        (sysfs / "rail0" / "mtu").write_text("9000\n")
        (sysfs / "rail0" / "carrier_changes").write_text("1\n")
        for c in ("rx_errors", "tx_errors", "rx_dropped", "tx_dropped"):
            (sysfs / "rail0" / "statistics" / c).write_text("0\n")
        none = alerts.subprocess.CompletedProcess([], 0, "", "")
        with patch.object(alerts.subprocess, "run", return_value=none):
            rows = alerts.rails(known={"rail0", "rail1"}, sysfs=sysfs)
        self.assertFalse(rows["rail0"]["has_address"])
        self.assertEqual(rows["rail1"]["operstate"], "missing")
        found = alerts.node_conditions({"rank": 0, "rails": rows})[0]
        self.assertIn("rail_down_rail0_rank0", found)
        self.assertIn("rail_down_rail1_rank0", found)
        state = self.root / "state"
        state.mkdir()
        alerts.write_json(state / "node-rank0.json", {"log_offset": None, "rails": {
            "rail1": {"rx_errors": 0, "tx_errors": 0, "carrier_changes": 1}}})
        (self.root / "logs").mkdir()
        with patch.object(alerts, "rails", return_value=rows):
            sample = alerts.node_sample(self.root, 0, {}, state)
        self.assertEqual(sample["rails"]["rail1"]["error_delta"], 0)

    def test_failed_subprobe_keeps_only_its_own_conditions(self):
        alerts.write_json(self.root / "alerts.json", {"announced": {
            "prefix_store_85pct_rank1": "x", "memavailable_low_rank1": "y"}})
        found, _ = self.conditions(roce=[{"rank": 1, "store_error": True, "memory": {}}])
        self.assertIn("prefix_store_85pct_rank1", found)
        self.assertNotIn("memavailable_low_rank1", found)

    def test_watchdog_reads_the_pool_against_the_decision(self):
        (self.root / "local/production-decision.json").write_text('{"observed_kv_tokens": 6580000}')
        found, _ = self.conditions(scrape="flare_total_kv_tokens 6000000\n")
        self.assertIn("kv_pool_below_release", found)
        self.assertNotIn("kv_pool_below_release",
                         self.conditions(scrape="flare_total_kv_tokens 6500000\n")[0])

    def test_huge_baseline_does_not_overflow(self):
        self.assertIn("kv_pool_below_release", alerts.capacity_condition(6_000_000, 10**400))

    def test_stat_failure_keeps_the_cursor(self):
        missing = self.root / "gone.log"
        self.assertEqual(alerts.scan_log(missing, 1234), ({"log_unreadable": 1}, 1234))
        self.assertEqual(alerts.scan_log(missing, None), ({}, None))

    def test_manual_report_does_not_move_cursors(self):
        (self.root / "logs").mkdir()
        (self.root / "logs/serve-rank0.log").write_text("x\n")
        with patch.object(alerts, "rails", return_value={}):
            alerts.node_sample(self.root, 0, {}, self.root / "state", commit=False)
            self.assertFalse((self.root / "state/node-rank0.json").exists())
            alerts.node_sample(self.root, 0, {}, self.root / "state")
            self.assertTrue((self.root / "state/node-rank0.json").exists())


class RecoveryBeforeAlertsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "local").mkdir()
        (self.root / "logs").mkdir()

    def test_try_restart_is_dispatched_even_when_alerts_raise(self):
        import http.client
        directory = self.root / "local/production-watchdog"
        directory.mkdir()
        (directory / "state.json").write_text(json.dumps({"schema": 1, "pending": 1, "attempts": []}))
        order = []
        with (
            patch.object(watchdog, "_runtime_defaults",
                         return_value=(self.root, "worker", 8001, ("head", "worker"))),
            patch.object(watchdog.socket, "gethostname", return_value="head"),
            patch.object(watchdog, "state", return_value="active"),
            patch.object(watchdog.subprocess, "run",
                         return_value=watchdog.subprocess.CompletedProcess([], 0)),
            patch.object(watchdog.subprocess, "check_output", return_value="0"),
            patch.object(watchdog, "roce_report", return_value=[]),
            patch.object(watchdog, "ensure_proxy", return_value="active"),
            patch.object(watchdog, "flare_healthy", return_value=False),
            patch.object(watchdog, "command", side_effect=lambda argv: order.append(argv[2])),
            patch.object(watchdog.alerts, "notify",
                         side_effect=http.client.BadStatusLine("x")),
            patch("builtins.print"),
        ):
            watchdog.main()
        self.assertEqual(order, ["try-restart"])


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
