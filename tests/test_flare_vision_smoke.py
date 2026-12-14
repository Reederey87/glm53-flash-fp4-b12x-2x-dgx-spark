import base64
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
            "flare": dict(LIMITS, input_modalities=["text"]),
        }
        with patch.object(smoke, "request", return_value={"data": [card]}):
            with self.assertRaises(ValueError):
                smoke.contract()
            card["flare"]["input_modalities"].append("image")
            self.assertEqual(smoke.contract()["limits"], LIMITS)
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
        chunk = json.dumps({"choices": [{"delta": {"content": "private"}}], "usage": usage(99)})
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
            with patch.object(smoke, "measure", side_effect=[hit, (row(0), dict(ZERO, disk=5))]):
                self.assertEqual(smoke.windows("run", LIMITS, prior)["turn"], hit[0])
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

    def test_queue_requires_overlap_and_identical_cold_replies(self):
        row = smoke.summarize({}, usage(123), "A")
        for changes in ({"output_sha256": "wrong"}, {"cached_tokens": 1}, {"end": 1}):
            batch = [dict(row, start=1, end=5) for _ in range(4)]
            batch[0].update(changes)
            with (
                patch.object(smoke, "fixture", return_value={}),
                patch.object(smoke, "measure", return_value=(batch, ZERO)),
                self.assertRaises(ValueError),
            ):
                smoke.seeded("r", LIMITS, [row] * 4)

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
            card = {"created": 7, "limits": LIMITS}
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
