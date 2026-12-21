import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import flare_arrival_bench as bench


class ArrivalBenchTests(unittest.TestCase):
    def test_summary_counts_holds_over_the_limit(self):
        rows = [{"ttft_s": 0.2, "during_decode": True} for _ in range(29)]
        rows.append({"ttft_s": 7.5, "during_decode": True})
        s = bench.summarize(rows, 2.0)
        self.assertEqual(s["arrivals"], 30)
        self.assertEqual(s["over_limit"], 1)
        self.assertEqual(s["ttft_p99_s"], 7.5)  # p99 of 30 is the worst arrival
        self.assertEqual(s["ttft_p50_s"], 0.2)
        self.assertTrue(s["all_during_decode"])
        rows[0]["during_decode"] = False
        self.assertFalse(bench.summarize(rows, 2.0)["all_during_decode"])

    def test_words_come_from_ordinary_tokens(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "tokenizer.json"
            path.write_text(json.dumps({"model": {"vocab": {"\u0120alpha": 5, "\u0120beta": 9}}}))
            self.assertEqual(bench.words(bench.token_table(path), [9, 5, 9]), "beta alpha beta")

    def test_during_uses_the_decode_delivery_times(self):
        arrival = {"start_s": 10.0, "ttft_s": 0.5}
        self.assertTrue(bench.during(arrival, [9.0, 9.9, 10.6]))
        self.assertFalse(bench.during(arrival, [9.0, 10.4]))   # decode stopped before the first output
        self.assertFalse(bench.during(arrival, [10.2, 11.0]))  # decode had not started delivering

    def test_receipt_keeps_the_decode_delivery_times(self):
        # verdict.py recomputes every overlap from them: the emitted decode row must not drop them.
        source = Path(bench.__file__).read_text()
        self.assertIn('emit({"kind": "decode", "rep": rep, **decode_row})', source)
        self.assertNotIn('!= "delivery_times_s"', source)

    def test_default_model_is_the_served_name(self):
        self.assertIn('default="nvidia/GLM-5.3-Flash-FP4-Local"', Path(bench.__file__).read_text())


if __name__ == "__main__":
    unittest.main()
