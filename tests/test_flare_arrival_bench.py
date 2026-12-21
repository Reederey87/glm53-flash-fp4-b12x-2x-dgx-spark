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
            self.assertEqual(bench.words(path, [9, 5, 9]), "beta alpha beta")


if __name__ == "__main__":
    unittest.main()
