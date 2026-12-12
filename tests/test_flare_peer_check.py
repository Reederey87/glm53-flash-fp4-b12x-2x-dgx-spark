import io
import sys
import unittest
from email.message import Message
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import flare_peer_check as peer

HEAD = "100.64.0.2"
CLIENT = "100.64.0.3"
OK = b'{"status":"ok"}'
GAUGE = b"flare_total_kv_tokens 6990336\n"
ANSWER = b'data: {"choices":[{"delta":{"content":"One"}}]}\n\n'
STOP = b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
DONE = b"data: [DONE]\n\n"


def reply(body, status=200):
    resp = io.BytesIO(body)
    resp.status = status
    resp.headers = Message()
    resp.headers["Content-Type"] = "text/event-stream; charset=utf-8"
    return resp


class PeerCheckTests(unittest.TestCase):
    def test_distinct_addresses(self):
        with patch("subprocess.check_output", return_value=CLIENT + "\n"):
            self.assertEqual(peer.peer_address(HEAD, "tailscale"), CLIENT)
            for head in (CLIENT, "127.0.0.1", "192.168.1.1", "localhost"):
                with self.assertRaises(ValueError):
                    peer.peer_address(head, "tailscale")

    def test_proof(self):
        with patch.object(
            peer,
            "request",
            side_effect=[
                reply(OK),
                reply(GAUGE),
                reply(b"", 403),
                reply(ANSWER + STOP + DONE),
                reply(OK),
            ],
        ) as send:
            record = peer.probe(HEAD, CLIENT)
            self.assertEqual(record["pool"], 6990336)
            self.assertEqual(record["sleep_http"], 403)
            self.assertTrue(record["stream"]["done"])
            self.assertEqual(
                send.call_args_list[2].args,
                (HEAD, CLIENT, "/v1/sleep", {"level": 0, "timeout_seconds": 0}),
            )
            self.assertTrue(send.call_args_list[3].args[3]["stream"])

    def test_inconclusive(self):
        for bad in (
            [reply(b'{"status":"sleeping"}')],
            [reply(OK), reply(b"")],
            *(
                [reply(OK), reply(GAUGE), reply(b"", status)]
                for status in (200, 302, 400, 404, 500)
            ),
        ):
            with patch.object(peer, "request", side_effect=bad), self.assertRaises(ValueError):
                peer.probe(HEAD, CLIENT)

    def test_stream_truncation(self):
        for stream in (
            ANSWER,
            STOP + DONE,
            ANSWER + DONE,
            ANSWER + STOP,
            ANSWER + STOP.replace(b"stop", b"length") + DONE,
            b'data: {"error":{}}\n' + DONE,
        ):
            with self.assertRaises(ValueError):
                peer.check_stream(reply(stream))
