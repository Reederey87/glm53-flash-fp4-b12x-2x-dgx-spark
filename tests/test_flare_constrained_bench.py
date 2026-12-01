import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import flare_constrained_bench as bench


class ConstrainedBenchTests(unittest.TestCase):
    def test_validate_strict_json_accepts_valid_payload(self):
        payload = {
            "summary": "Roll out cleanly.",
            "steps": [
                {"id": i, "title": f"Step {i}", "detail": f"Detail {i}"}
                for i in range(1, 6)
            ],
            "risk_level": "low",
        }
        bench.validate_strict_json(payload)

    def test_validate_strict_json_rejects_extra_keys_or_bad_bounds(self):
        bad = {
            "summary": "x",
            "steps": [{"id": 1, "title": "a", "detail": "b"}],
            "risk_level": "low",
        }
        with self.assertRaisesRegex(ValueError, "out of bounds"):
            bench.validate_strict_json(bad)

        bad_risk = {
            "summary": "x",
            "steps": [{"id": i, "title": "a", "detail": "b"} for i in range(4)],
            "risk_level": "critical",
        }
        with self.assertRaisesRegex(ValueError, "risk_level"):
            bench.validate_strict_json(bad_risk)

    def test_safe_spec_delta_handles_zero_draft_clamped_baseline(self):
        before = {
            "flare_accepted_draft_tokens_total": 100.0,
            "flare_verification_draft_tokens_total": 150.0,
            "flare_draft_request_rounds_total": 50.0,
            "flare_verification_request_rounds_total": 50.0,
        }
        after_clamped = {
            "flare_accepted_draft_tokens_total": 100.0,
            "flare_verification_draft_tokens_total": 150.0,
            "flare_draft_request_rounds_total": 50.0,
            "flare_verification_request_rounds_total": 250.0,
        }
        delta = bench.safe_spec_delta(before, after_clamped)
        self.assertEqual(delta["drafts"], 0.0)
        self.assertEqual(delta["zero_draft_rounds"], 200.0)
        self.assertEqual(delta["acceptance_length"], 1.0)
        self.assertEqual(delta["draft_accept_rate"], 0.0)

        after_spec = {
            "flare_accepted_draft_tokens_total": 200.0,
            "flare_verification_draft_tokens_total": 300.0,
            "flare_draft_request_rounds_total": 100.0,
            "flare_verification_request_rounds_total": 100.0,
        }
        delta_spec = bench.safe_spec_delta(before, after_spec)
        self.assertAlmostEqual(delta_spec["acceptance_length"], 3.0)
        self.assertAlmostEqual(delta_spec["draft_accept_rate"], 100.0 / 150.0)


if __name__ == "__main__":
    unittest.main()
