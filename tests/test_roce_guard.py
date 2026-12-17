import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import flare_watchdog as guard


class RoceGuardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "logs").mkdir()
        self.log = self.root / "logs/serve-rank0.log"
        self.log.write_text("healthy\n")

    def sample(self, uptime, journal=b""):
        run = subprocess.run

        def dispatch(cmd, **kwargs):
            if cmd[0] == "journalctl":
                return subprocess.CompletedProcess(cmd, 0 if journal else 1, journal, b"")
            return run(cmd, **kwargs)

        with (
            patch.object(guard, "native_uptime", return_value=uptime),
            patch.object(subprocess, "run", side_effect=dispatch),
        ):
            return guard.roce_sample(self.root, 0)

    def test_log_and_journal_hit_have_priority(self):
        self.assertEqual(
            self.sample(None, b"RoCE sequence space exhausted")["severity"], "CRITICAL"
        )
        self.log.write_text("RoCE sequence space exhausted at 2147483648; recreate the transport\n")
        result = self.sample(900000)
        self.assertEqual(result["severity"], "CRITICAL")
        self.assertTrue(result["sequence_exhausted"])

    def test_journal_scan_is_scoped_to_the_rank_unit(self):
        seen = []
        run = subprocess.run

        def dispatch(cmd, **kwargs):
            if cmd[0] == "journalctl":
                seen.append(cmd)
                return subprocess.CompletedProcess(cmd, 1, b"", b"")
            return run(cmd, **kwargs)

        self.root.joinpath("logs/serve-rank1.log").write_text("healthy\n")
        with (
            patch.object(guard, "native_uptime", return_value=60),
            patch.object(subprocess, "run", side_effect=dispatch),
        ):
            sample = guard.roce_sample(self.root, 1)
        self.assertNotIn("scan_error", sample)
        cmd = seen[0]
        self.assertEqual(cmd[cmd.index("-u") + 1], "b12x-flare@1.service")
        self.assertIn("-b", cmd)
        self.assertIn("--user", cmd)

    def test_week_boundary(self):
        self.assertNotIn("severity", self.sample(604800))
        sample = self.sample(604801)
        self.assertEqual(sample["process_uptime_seconds"], 604801)
        self.assertIn("planned", sample["recommendation"])

    def test_worker_warning_and_ssh_failure_are_observations_only(self):
        with (
            patch.object(guard, "roce_sample", return_value={"rank": 0}),
            patch.object(
                guard,
                "command",
                side_effect=[json.dumps({"rank": 1, "severity": "CRITICAL"}), OSError("offline")],
            ) as runner,
        ):
            self.assertEqual(guard.roce_report(self.root, "worker")[1]["severity"], "CRITICAL")
            self.assertTrue(guard.roce_report(self.root, "worker")[1]["scan_error"])
            for call in runner.call_args_list:
                self.assertEqual(call.args[0][-2:], ["--roce-rank", "1"])
