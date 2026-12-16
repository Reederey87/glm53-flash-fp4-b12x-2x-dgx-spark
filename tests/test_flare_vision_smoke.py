import base64
import gzip
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import flare_vision_smoke as smoke

LIMITS = {
    "max_images_per_prompt": 1024,
    "max_image_tokens_per_image": 8000,
    "max_image_tokens_per_prompt": 100000,
    "image_feature_window_tokens": 8192,
    "max_image_pixels": 64000000,
    "max_image_bytes": 33554432,
}
ZERO = dict.fromkeys(smoke.COUNTERS, 0)


def usage(n, cached=0):
    return {
        "prompt_tokens": n + 15,
        "completion_tokens": 5,
        "prompt_tokens_details": {"multimodal_tokens": {"image": n}, "cached_tokens": cached},
    }


class VisionSmokeTests(unittest.TestCase):
    def test_model_contract(self):
        card = {
            "created": 1,
            "id": smoke.MODEL,
            "root": smoke.MODEL,
            "flare": dict(
                LIMITS,
                input_modalities=["text"],
                sampling_ranges={"temperature": {"min": 0.949999988, "max": 1.0}},
            ),
        }
        with patch.object(smoke, "request", return_value={"data": [card]}):
            with self.assertRaises(ValueError):
                smoke.contract()
            card["flare"]["input_modalities"].append("image")
            self.assertEqual(smoke.contract()["limits"], LIMITS)
            card["flare"]["sampling_ranges"]["temperature"]["min"] = 0.96
            with self.assertRaisesRegex(ValueError, "temperature"):
                smoke.contract()
            card["flare"]["sampling_ranges"]["temperature"]["min"] = 0.95
            card["flare"]["max_image_pixels"] = False
            with self.assertRaises(ValueError):
                smoke.contract()

    def test_formats(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("requires the vision dependency group")
        for fmt in ("PNG", "JPEG", "WEBP", "GIF"):
            parts = smoke.chat("test", count=4, fmt=fmt)["messages"][1]["content"][:-1]
            self.assertEqual(len({p["image_url"]["url"] for p in parts}), 4)
            for part in parts:
                uri, data = part["image_url"]["url"].split(",")
                self.assertEqual(uri, "data:image/" + fmt.lower() + ";base64")
                with Image.open(io.BytesIO(base64.b64decode(data))) as image:
                    image.load()
                    self.assertEqual((image.format, image.size), (fmt, (512, 512)))
                    self.assertFalse(getattr(image, "is_animated", False))

    def test_loopback_stream(self):
        payload = {"model": smoke.MODEL, "stream": True}
        chunk = json.dumps(
            {
                "choices": [{"delta": {"content": "private"}, "finish_reason": "stop"}],
                "usage": usage(99),
            }
        )
        with patch.object(smoke, "HTTPConnection") as client:
            response = client.return_value.getresponse.return_value
            response.status = 200
            chunk = b"data: " + chunk.encode()
            response.__iter__.return_value = [chunk, b"data: [DONE]"]
            row = smoke.request(smoke.CHAT, payload)
            client.assert_called_once_with("127.0.0.1", 8001, timeout=300)
            self.assertNotIn("private", json.dumps(row))
            self.assertEqual(row["image_tokens"], 99)
            response.__iter__.return_value = [chunk]
            with self.assertRaisesRegex(ValueError, "incomplete"):
                smoke.request(smoke.CHAT, payload)
            response.status = 302
            with self.assertRaisesRegex(ValueError, "302"):
                smoke.request(smoke.CHAT, payload)
            response.status = 413
            self.assertEqual(smoke.request(smoke.CHAT, payload, 413), 413)

    def test_stream_distinguishes_reasoning_from_visible_answer(self):
        def event(delta, finish=None):
            choice = {"delta": delta, "finish_reason": finish}
            return b"data: " + json.dumps({"choices": [choice]}).encode()

        reason = event({"reasoning_content": "hidden"})
        answer = event({"content": "blue"})
        stats = dict(usage(99), completion_tokens_details={"reasoning_tokens": 1})
        body = {"stream": True, "thinking_token_budget": 64, "max_tokens": 256}
        with patch.object(smoke, "HTTPConnection") as client:
            response = client.return_value.getresponse.return_value
            response.status = 200

            def stream(parts, finish):
                counts = b"data: " + json.dumps({"choices": [], "usage": stats}).encode()
                response.__iter__.return_value = [
                    *parts,
                    event({}, finish),
                    counts,
                    b"data: [DONE]",
                ]
                return smoke.request(smoke.CHAT, body)

            with patch.object(smoke.time, "monotonic", side_effect=[10, 11, 13, 15]):
                row = stream([reason, answer], "stop")
            self.assertEqual(row["ttft_s"], 1)
            self.assertEqual(row["first_content_s"], 3)
            self.assertEqual(row["times"], [11, 13])
            self.assertEqual(row["output_sha256"], smoke.digest("blue"))
            self.assertEqual(row["reasoning_tokens"], 1)
            blank = event({"content": "  "})
            with patch.object(smoke.time, "monotonic", side_effect=[10, 11, 12, 13, 15]):
                row = stream([event({"reasoning": "wait"}), blank, answer], "stop")
            self.assertEqual((row["ttft_s"], row["first_content_s"]), (1, 3))
            with self.assertRaisesRegex(ValueError, "visible"):
                stream([blank], "stop")
            stats.update(completion_tokens=68, completion_tokens_details={"reasoning_tokens": 65})
            with self.assertRaisesRegex(ValueError, "reasoning usage"):
                stream([answer], "stop")
            with self.assertRaisesRegex(ValueError, "visible"):
                stream([reason], "stop")
            for finish in ("length", None, "error"):
                with self.assertRaisesRegex(ValueError, "incomplete"):
                    stream([answer], finish)
            body["ignore_eos"] = True
            del body["thinking_token_budget"]
            self.assertEqual(stream([answer], "length")["finish_reason"], "length")
            control = stream([reason], "length")
            self.assertIsNone(control["first_content_s"])
            self.assertEqual(control["output_sha256"], smoke.digest(""))

    def test_incomplete_synthetic_answer(self):
        body = smoke.chat("test", count=0)
        self.assertEqual(body["thinking_token_budget"], 64)
        self.assertNotIn("chat_template_kwargs", body)
        choice = {"message": {"content": "blue"}, "finish_reason": "length"}
        stats = usage(0)
        with patch.object(smoke, "request", return_value={"choices": [choice], "usage": stats}):
            with self.assertRaisesRegex(ValueError, "incomplete"):
                smoke.answer(body)
            choice["finish_reason"] = "stop"
            with self.assertRaisesRegex(ValueError, "reasoning usage"):
                smoke.answer(body)
            stats["completion_tokens_details"] = None
            with self.assertRaisesRegex(ValueError, "reasoning usage"):
                smoke.answer(body)
            stats.update(completion_tokens=67, completion_tokens_details={"reasoning_tokens": 65})
            with self.assertRaisesRegex(ValueError, "reasoning usage"):
                smoke.answer(body)
            stats["completion_tokens_details"]["reasoning_tokens"] = 64
            self.assertEqual(smoke.answer(body)["reasoning_tokens"], 64)
            for text in (None, "   "):
                choice["message"]["content"] = text
                with self.assertRaisesRegex(ValueError, "empty output"):
                    smoke.answer(body)

    def test_only_image_has_budget_under_mixed_load(self):
        def respond(path, body, ready=None):
            self.assertEqual(body["temperature"], 0.95)
            if ready is not None:
                ready.set()
                self.assertNotIn("thinking_token_budget", body)
                self.assertTrue(body["ignore_eos"])
                self.assertEqual(body["max_tokens"], 1200)
                return {
                    "completion_tokens": 1200,
                    "cached_tokens": 0,
                    "image_tokens": 0,
                    "times": [0, 1.5, 3],
                }
            self.assertEqual(body["thinking_token_budget"], 64)
            self.assertNotIn("ignore_eos", body)
            return {"start": 1, "end": 2, "cached_tokens": 0, "image_tokens": 99}

        with (
            patch.object(smoke, "fixture", return_value={}),
            patch.object(smoke, "settled", side_effect=[ZERO, dict(ZERO, tower=1)]),
            patch.object(smoke, "request", side_effect=respond) as send,
        ):
            smoke.mixed("test", smoke.SIZES[-1], LIMITS, 0.5)
            self.assertEqual(send.call_count, 4)

    def test_early_refusal_requires_real_413(self):
        with patch.object(smoke, "HTTPConnection") as client:
            conn = client.return_value
            conn.request.side_effect = BrokenPipeError
            conn.getresponse.return_value.status = 413
            self.assertEqual(smoke.request(smoke.CHAT, {}, 413), 413)
            conn.getresponse.return_value.status = 400
            with self.assertRaises(ValueError):
                smoke.request(smoke.CHAT, {}, 413)
            with self.assertRaises(BrokenPipeError):
                smoke.request(smoke.CHAT, {})

    def test_oversized_body_decodes_past_limit(self):
        body = smoke.chat("size", count=0)
        packed = smoke.oversized_gzip(body, limit=1 << 20)
        self.assertLess(len(packed), 64 * 1024)
        sent = json.loads(gzip.decompress(packed))
        self.assertGreater(len(sent["messages"][-1]["content"]), 1 << 20)
        self.assertEqual(set(sent["messages"][-1]["content"]), {"A"})
        self.assertEqual(sent | {"messages": body["messages"]}, body)
        self.assertEqual(sent["messages"][:-1], body["messages"][:-1])
        # The default exceeds the 256 MiB server cap, the largest limit Ignition can set.
        unpacker, size = smoke.zlib.decompressobj(wbits=31), 0
        packed = smoke.oversized_gzip(body)
        for i in range(0, len(packed), 4096):
            size += len(unpacker.decompress(packed[i : i + 4096]))
        self.assertGreater(size, 256 * 1024**2)

    def test_gzip_request_headers_and_error_detail(self):
        with patch.object(smoke, "HTTPConnection") as client:
            conn = client.return_value
            conn.getresponse.return_value.status = 413
            self.assertEqual(smoke.request(smoke.CHAT, status=413, gzip_payload=b"x"), 413)
            method, path, payload, headers = conn.request.call_args.args
            self.assertEqual((method, path, payload), ("POST", smoke.CHAT, b"x"))
            self.assertEqual(headers["Content-Encoding"], "gzip")
            conn.getresponse.return_value.status = 400
            conn.getresponse.return_value.read.return_value = b"context_length_exceeded"
            with self.assertRaisesRegex(ValueError, "400, expected 413: context_length_exceeded"):
                smoke.request(smoke.CHAT, status=413, gzip_payload=b"x")

    def test_refusals_probe_body_limit_with_gzip(self):
        calls = []

        def fake(path, body=None, status=200, ready=None, gzip_payload=None):
            calls.append((path, body, status, gzip_payload))
            return status

        literal = (smoke.summarize({}, usage(0), "x") | {"image_tokens": 0}, ZERO)
        with (
            patch.object(smoke, "request", side_effect=fake),
            patch.object(smoke, "oversized_gzip", return_value=b"packed"),
            patch.object(smoke, "measure", return_value=literal),
        ):
            smoke.refusals()
        self.assertIn((smoke.CHAT, None, 413, b"packed"), calls)
        self.assertFalse(any(status == 413 and body is not None for _, body, status, _ in calls))

    def test_missing_or_invalid_metrics(self):
        with (
            patch.object(smoke, "request", return_value="flare_active_requests 0"),
            self.assertRaisesRegex(ValueError, "missing"),
        ):
            smoke.settled()
        for before, after in (
            (ZERO, ZERO),
            (dict(ZERO, stored=1), dict(ZERO, tower=1)),
            (ZERO, dict(ZERO, errors=1, tower=1)),
        ):
            with (
                patch.object(smoke, "settled", side_effect=[before, after]),
                self.assertRaises(ValueError),
            ):
                smoke.measure(lambda: None)

    def test_usage(self):
        for n, cached, reuse in (
            (0, 0, False),
            (8001, 0, False),
            (99, 99, False),
            (99, 12, True),
            (99, True, True),
        ):
            with self.assertRaises(ValueError):
                smoke.check(smoke.summarize({}, usage(n, cached), "a"), LIMITS, reuse=reuse)
        with self.assertRaises(ValueError):
            smoke.summarize({}, usage(1), " ")

    def test_window_restore_and_disk_replay(self):
        def row(cached):
            return smoke.summarize({}, usage(13455, cached), "a")

        cold = (row(0), dict(ZERO, restore=1, stored=5, tower=5))
        hit = (row(13455), ZERO)
        with patch.object(smoke, "fixture", return_value={}):
            with patch.object(smoke, "measure", side_effect=[cold, hit, hit]):
                prior = smoke.windows("run", LIMITS)
            self.assertTrue(prior["repeat_matches_cold"])
            other = (dict(hit[0], output_sha256=smoke.digest("b")), ZERO)
            with patch.object(smoke, "measure", side_effect=[cold, other, hit]):
                self.assertFalse(smoke.windows("run", LIMITS)["repeat_matches_cold"])
            with patch.object(smoke, "measure", side_effect=[hit, (row(0), dict(ZERO, disk=5))]):
                replay = smoke.windows("run", LIMITS, prior)
            self.assertEqual(replay["turn"], hit[0])
            self.assertTrue(replay["turn_matches_prior"])
            changed = dict(hit[0], output_sha256=smoke.digest("b"), completion_tokens=2)
            with patch.object(
                smoke, "measure", side_effect=[(changed, ZERO), (row(0), dict(ZERO, disk=5))]
            ):
                self.assertFalse(smoke.windows("run", LIMITS, prior)["turn_matches_prior"])
            with (
                patch.object(
                    smoke,
                    "measure",
                    side_effect=[
                        (dict(hit[0], prompt_tokens=hit[0]["prompt_tokens"] + 1), ZERO),
                        (row(0), dict(ZERO, disk=5)),
                    ],
                ),
                self.assertRaisesRegex(ValueError, "restart request"),
            ):
                smoke.windows("run", LIMITS, prior)
            with (
                patch.object(smoke, "measure", side_effect=[hit, (row(0), dict(ZERO, disk=4))]),
                self.assertRaisesRegex(ValueError, "disk"),
            ):
                smoke.windows("run", LIMITS, prior)
            with (
                patch.object(smoke, "measure", return_value=(row(0), dict(ZERO, stored=5))),
                self.assertRaisesRegex(ValueError, "restore"),
            ):
                smoke.windows("run", LIMITS)

    def test_queue_requires_overlap_and_identical_fixtures(self):
        row = smoke.summarize({}, usage(123), "A")
        for changes in (
            {"input_sha256": "wrong"},
            {"image_tokens": 124},
            {"cached_tokens": 1},
            {"end": 1},
        ):
            batch = [dict(row, start=1, end=5) for _ in range(4)]
            batch[0].update(changes)
            record = {}
            with (
                patch.object(smoke, "fixture", return_value={}),
                patch.object(smoke, "measure", return_value=(batch, ZERO)),
                self.assertRaises(ValueError),
            ):
                smoke.seeded("r", LIMITS, [row] * 4, record)
            self.assertEqual(record["requests"], batch)

    def test_queue_rows_survive_failed_counter_checks(self):
        row = smoke.summarize({}, usage(123), "A")
        counters = [ZERO, dict(ZERO, tower=3)]
        record = {}
        with (
            patch.object(smoke, "fixture", return_value={}),
            patch.object(smoke, "answer", return_value=row),
            patch.object(smoke, "settled", side_effect=counters),
            self.assertRaisesRegex(ValueError, "tower"),
        ):
            smoke.seeded("r", LIMITS, [row] * 4, record)
        self.assertEqual(len(record["requests"]), 4)

    def test_queue_reports_changed_sampled_reply(self):
        row = smoke.summarize({}, usage(123), "A")
        batch = [dict(row, start=1, end=5) for _ in range(4)]
        batch[2]["output_sha256"] = smoke.digest("B")
        with (
            patch.object(smoke, "fixture", return_value={}),
            patch.object(smoke, "measure", return_value=(batch, ZERO)),
        ):
            queue = smoke.seeded("r", LIMITS, [row] * 4)
        self.assertEqual(queue["replies_match_solo"], [True, True, False, True])

    def test_interference_requires_progress_and_bounds(self):
        image = {"start": 1, "end": 2, "size": smoke.SIZES[1]}
        rows = [{"times": [0, 1.5, 3]}] * 3
        self.assertFalse(smoke.overlap(rows, image, 0.5)["within_bound"])
        image["size"] = smoke.SIZES[-1]
        self.assertTrue(smoke.overlap(rows, image, 0.5)["within_bound"])
        with self.assertRaises(ValueError):
            smoke.overlap([{"times": [0, 3]}, *rows[1:]], image, 0.5)

    def test_overlapping_stall_is_not_diluted_by_text_tail(self):
        times = [i / 100 for i in range(201)] + [4, 4.1, 4.2, 4.3]
        image = {"start": 2.01, "end": 4.15, "size": smoke.SIZES[1]}
        result = smoke.overlap([{"times": times}] * 3, image, 0.5)
        self.assertLess(result["full_p99_s"], 0.5)
        self.assertEqual(result["p99_s"], 2.0)
        self.assertFalse(result["within_bound"])

    def test_replay_requires_new_server(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "receipt.json"
            prior = Path(tmp) / "matrix.json"
            card = {"created": 7, "limits": LIMITS, "temperature": 0.95}
            prior.write_text(json.dumps(dict(card, run="r", phase="matrix", passed=True)))
            with (
                patch.object(smoke, "contract", return_value=card),
                patch.object(
                    sys,
                    "argv",
                    ["smoke", "replay", "--run", "r", "--prior", str(prior), "--out", str(out)],
                ),
                self.assertRaisesRegex(ValueError, "prior"),
            ):
                smoke.main()
            self.assertFalse(out.exists())
