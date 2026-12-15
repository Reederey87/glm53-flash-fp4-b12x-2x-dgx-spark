import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import flare_vision_coco as coco


class CocoTests(unittest.TestCase):
    def test_verify_before_reading_archive(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "coco.zip"
            p.write_bytes(b"x")
            with self.assertRaisesRegex(ValueError, "size"):
                coco.dataset(p)
            with p.open("wb") as f:
                f.truncate(6983030)
            with self.assertRaisesRegex(ValueError, "unrecognized"):
                coco.dataset(p)

    def test_boxes(self):
        self.assertEqual(coco.classes(b"1 .5 .5 .1 .2\n3 .5 .5 .5 .8"), (3, {1, 3}))
        for data in (b"", b"80 .5 .5 1 1", b"0 .5 .5 1", b"0 .5 .5 nan 1", b"0 .1 .5 0 1"):
            with self.assertRaises(ValueError):
                coco.classes(data)

    def test_balanced_negatives(self):
        labels = {0: (1, {1, 2}), 1: (2, {2}), 2: (3, {3}), 3: (3, {3})}
        assigned = coco.negatives(labels)
        self.assertEqual(Counter(assigned.values()), Counter([1, 2, 3, 3]))
        for i, c in assigned.items():
            self.assertNotIn(c, labels[i][1])
        with self.assertRaises(ValueError):
            coco.negatives({0: (1, {1})})

    def test_nonanswers_and_no_labels(self):
        with patch.object(
            coco, "query", side_effect=[({}, "A dog sits."), ({}, "yes."), ({}, "no maybe")]
        ):
            row, _ = coco.probe(b"jpeg", (7, 3))
        self.assertEqual(row["answers"], {3: {"answer": "yes"}, 7: {"answer": "invalid"}})
        with patch.object(coco, "query", return_value=({}, "A dog sits.")) as query:
            row, _ = coco.probe(b"jpeg", ())
        self.assertEqual(row["answers"], {})
        query.assert_called_once_with(b"jpeg", coco.CAPTION)

    def test_require_visual_work_and_complete_output(self):
        usage = {
            "prompt_tokens_details": {"cached_tokens": 0},
            "completion_tokens_details": {"reasoning_tokens": 1},
            "prompt_tokens": 50,
            "completion_tokens": 2,
        }
        choice = {"message": {"content": "No"}, "finish_reason": "stop"}
        with patch.object(
            coco, "request", return_value={"choices": [choice], "usage": usage}
        ) as http:
            with self.assertRaises(ValueError):
                coco.query(b"jpeg", "Test")
            usage["prompt_tokens_details"]["multimodal_tokens"] = {"image": 42}
            choice["finish_reason"] = "length"
            with self.assertRaises(ValueError):
                coco.query(b"jpeg", coco.CAPTION)
            self.assertEqual(coco.query(b"jpeg", "Test")[1], "")
            choice["finish_reason"] = "stop"
            self.assertEqual(coco.query(b"jpeg", "Test")[1], "No")
            choice["message"]["content"] = None
            self.assertEqual(coco.query(b"jpeg", "Test")[1], "")
            with self.assertRaises(ValueError):
                coco.query(b"jpeg", coco.CAPTION)
            choice["finish_reason"] = "error"
            with self.assertRaises(ValueError):
                coco.query(b"jpeg", "Test")
        content = http.call_args.args[1]["messages"][0]["content"]
        self.assertEqual(content[0]["image_url"]["url"], "data:image/jpeg;base64,anBlZw==")

    def test_reasoning_and_final_answer_budgets(self):
        for prompt, budget, total in (("Yes or no?", 24, 48), (coco.CAPTION, 96, 192)):
            result = {
                "choices": [{"message": {"content": "Yes"}, "finish_reason": "stop"}],
                "usage": {
                    "prompt_tokens": 20,
                    "prompt_tokens_details": {
                        "cached_tokens": 0,
                        "multimodal_tokens": {"image": 5},
                    },
                    "completion_tokens": budget + 2,
                    "completion_tokens_details": {"reasoning_tokens": budget},
                },
            }
            with patch.object(coco, "request", return_value=result) as http:
                row, _ = coco.query(b"jpeg", prompt)
                body = http.call_args.args[1]
                self.assertEqual(body["max_tokens"], total)
                self.assertEqual(body["temperature"], 0.95)
                self.assertEqual(body["thinking_token_budget"], budget)
                self.assertNotIn("chat_template_kwargs", body)
                self.assertNotIn("reasoning_effort", body)
                self.assertEqual(row["reasoning_tokens"], budget)
                self.assertEqual(row["thinking_token_budget"], budget)
                result["usage"]["completion_tokens_details"]["reasoning_tokens"] += 1
                with self.assertRaisesRegex(ValueError, "reasoning usage"):
                    coco.query(b"jpeg", prompt)

    def test_scoring(self):
        pairs = {i: (1, 2) for i in range(126)}
        rows = {i: {"answers": {1: {"answer": "yes"}, 2: {"answer": "no"}}} for i in range(128)}
        with self.assertRaises(ValueError):
            coco.score({}, pairs)
        self.assertTrue(coco.score(rows, pairs)["passed"])
        rows[0]["answers"][2]["answer"] = "invalid"
        self.assertFalse(coco.score(rows, pairs)["passed"])
        for i in range(12):
            rows[i]["answers"][2]["answer"] = "yes"
        self.assertTrue(coco.score(rows, pairs)["passed"])
        rows[12]["answers"][2]["answer"] = "yes"
        self.assertFalse(coco.score(rows, pairs)["passed"])
        for row in rows.values():
            row["answers"][2]["answer"] = "yes"
        summary = coco.score(rows, pairs)
        self.assertFalse(summary["passed"])
        self.assertEqual(summary["accuracy"], 0.5)
