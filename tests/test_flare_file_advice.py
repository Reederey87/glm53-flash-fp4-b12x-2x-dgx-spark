import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from flare_release_file_cache import release


class FileAdviceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        (self.root / 'cores').mkdir()
        (self.root / 'cores/data').write_bytes(b'core')
        self.disk = self.root / 'prefix-cache'
        self.recipe = {'prefix_cache_disk': str(self.disk)}
        self.file = self.disk / 'nested/test.ckpt'
        self.file.parent.mkdir(parents=True)
        self.file.write_bytes(b'preserve')
        (self.disk / 'incomplete.tmp').write_text('skip')
        (self.disk / 'alias.ckpt').symlink_to(self.file)
        self.enterContext(patch.object(os, 'POSIX_FADV_DONTNEED', 4, create=True))
        self.advise = self.enterContext(patch.object(os, 'posix_fadvise', create=True))

    def test_core_and_completed_prefix_only(self):
        result = release(self.root, self.recipe)
        self.assertEqual(self.advise.call_count, 2)
        self.assertEqual(result['prefix_cache'], {'files': 1, 'file_bytes_advised': 8})
        self.assertEqual(result['file_bytes_advised'], 4)
        self.assertTrue(result['memory_gate_still_required'])
        self.assertEqual(self.file.read_bytes(), b'preserve')

    def test_off_skips_prefix(self):
        self.assertEqual(release(self.root, {})['prefix_cache']['files'], 0)
        self.assertEqual(self.advise.call_count, 1)

    def test_reject_directory_alias_or_escape(self):
        alias = self.root / 'alias'
        alias.symlink_to(self.disk, target_is_directory=True)
        for path in [alias, self.root.parent, self.root]:
            with self.assertRaises(RuntimeError):
                release(self.root, {'prefix_cache_disk': str(path)})

    def test_mutation_is_detected(self):
        def mutate(fd, *args):
            if os.fstat(fd).st_ino == self.file.stat().st_ino:
                self.file.write_bytes(b'changed file')

        self.advise.side_effect = mutate
        with self.assertRaisesRegex(RuntimeError, 'changed'):
            release(self.root, self.recipe)
