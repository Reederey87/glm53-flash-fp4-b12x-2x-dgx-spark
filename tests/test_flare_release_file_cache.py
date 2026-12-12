import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from flare_release_file_cache import release_prefix_payloads


class PayloadAdviceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.directory = self.root / "prefix-cache"
        self.directory.mkdir()
        self.file = self.directory / "done.ckpt"
        self.file.write_bytes(b"a" * 98304)
        self.sync = self.enterContext(patch("os.fdatasync", create=True))
        self.advise = self.enterContext(patch("os.posix_fadvise", create=True))
        self.enterContext(patch("os.POSIX_FADV_DONTNEED", 4, create=True))

    def test_skip_metadata_links_temps_and_special_files(self):
        outside = self.root / "external"
        outside.mkdir()
        other = outside / "large.ckpt"
        other.write_bytes(b"b" * 81920)
        (self.directory / "subdir").symlink_to(outside)
        (self.directory / "link.ckpt").symlink_to(other)
        (self.directory / "hard.ckpt").hardlink_to(other)
        (self.directory / "tiny.ckpt").write_bytes(b"z" * 65536)
        (self.directory / "pending.ckpt.tmp").write_bytes(b"x" * 98304)
        os.mkfifo(self.directory / "pipe.ckpt")
        result = release_prefix_payloads(self.directory)
        self.assertEqual(result, {"files": 1, "bytes_advised": 32768, "errors": 0, "offset": 65536})
        self.sync.assert_called_once()
        self.advise.assert_called_once_with(self.sync.call_args.args[0], 65536, 0, 4)
        self.assertEqual(self.file.read_bytes(), b"a" * 98304)

    def test_no_cache_or_linked_root(self):
        missing = self.root / "not-yet-created"
        self.assertEqual(release_prefix_payloads(missing)["files"], 0)
        missing.symlink_to(self.directory)
        self.assertEqual(release_prefix_payloads(missing)["files"], 0)
        self.advise.assert_not_called()

    def test_advice_failure_reported(self):
        self.advise.side_effect = OSError("unavailable")
        result = release_prefix_payloads(self.directory)
        self.assertEqual((result["files"], result["errors"]), (0, 1))

    def test_concurrent_change_detected(self):
        self.advise.side_effect = lambda *_: self.file.write_bytes(b"changed")
        with self.assertRaisesRegex(RuntimeError, "changed during"):
            release_prefix_payloads(self.directory)
