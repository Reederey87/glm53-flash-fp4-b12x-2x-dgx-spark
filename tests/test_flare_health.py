import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import flare_production
import flare_run
import flare_watchdog


class HealthTests(unittest.TestCase):
    def test_health_contract(self):
        fixtures = [
            (200, b'{"status":"ok"}', True),
            (200, b'{"status":"sleeping","level":1}', False),
            (503, b'{"status":"ok"}', False),
            (200, b'', False),
            (200, b'[]', False),
            (200, b'{"other":"ok"}', False),
            (200, b'{"status":"ok"}' + b' ' * 4096, False),
            (200, b'\xff', False),
        ]
        for module in (flare_run, flare_production, flare_watchdog):
            for status, body, expected in fixtures:
                with self.subTest(module=module.__name__, status=status, body=body[:32]):
                    response = io.BytesIO(body)
                    response.status = status
                    with patch("urllib.request.urlopen", return_value=response) as request:
                        self.assertIs(module.flare_healthy(8001, timeout=3), expected)
                        request.assert_called_once_with("http://127.0.0.1:8001/health", timeout=3)

    def test_unreachable(self):
        with patch("urllib.request.urlopen", side_effect=TimeoutError):
            self.assertFalse(flare_run.flare_healthy(8001, timeout=2))
