import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import flare_refresh_stack as stack
from flare_candidate import RECIPE, load_recipe, stack_directory
from flare_run import prepare_launch, verify_native_arm

FLASH = 'flashinfer-python = { git = "https://github.com/local-inference-lab/flashinfer.git", branch = "main" }'
IGNITION = (
    'ignition = { git = "https://github.com/NVIDIA/hyperflare-inference.git", branch = "main" }'
)


class RefreshStackTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.base = self.root / "upstream" / stack.RELEASE_DIR
        self.project = self.base / "hyperflare-recipes"
        self.old = self.root / "upstream/s5-stack"
        (self.old / "flare").mkdir(parents=True)
        self.text = dict(load_recipe(RECIPE), runtime_root=str(self.root))
        self.refresh = self.text | {
            name.replace("-", "_") + "_revision": rev for name, rev in stack.REVISIONS.items()
        }

    def test_no_fallback_and_exact_pins(self):
        self.assertEqual(stack_directory(self.text), self.old)
        for recipe in (self.refresh, dict(self.refresh, vision=True, image_concurrency=1)):
            for rank in (0, 1):
                self.assertEqual(prepare_launch(recipe, rank)[1], self.project)
                with self.assertRaisesRegex(ValueError, "native arm"):
                    verify_native_arm(recipe, ["flare"])
            for key in ("hyperflare_recipes_revision", "flashinfer_revision"):
                with self.assertRaisesRegex(ValueError, "pin"):
                    stack_directory(recipe | {key: self.text[key]})
        with self.assertRaisesRegex(ValueError, "dedicated"):
            stack.audit(self.old, pin=True)

    def test_lock_is_portable_and_exact(self):
        contents = stack.verified_lock(stack.LOCK)
        self.assertEqual(hashlib.sha256(contents).hexdigest(), stack.LOCK_SHA256)
        with self.assertRaisesRegex(ValueError, "local ignition"):
            stack.check_lock(
                contents.decode().replace('editable = "../flare"', 'editable = "../s5-stack/flare"')
            )
        copy = self.root / "uv.lock"
        copy.write_bytes(contents + b"\n")
        with self.assertRaisesRegex(ValueError, "lock drift"):
            stack.verified_lock(copy)

    def test_pillow_pin_and_lock_must_agree(self):
        before = FLASH + '\n"Pillow==12.3.0",'
        self.assertIn('"Pillow==13.0.0",', stack.pin_project("flare", before))
        with self.assertRaisesRegex(ValueError, "Pillow"):
            stack.pin_project("flare", FLASH)
        with self.assertRaisesRegex(ValueError, "Pillow"):
            stack.check_lock(
                stack.LOCK.read_text().replace('version = "13.0.0"', 'version = "12.3.0"')
            )

    def test_pin_only_clean_checkouts_then_audit(self):
        def fake_git(path, *args):
            if args[0] == "rev-parse":
                return stack.REVISIONS[path.name]
            if args[0] == "show":
                return FLASH + (
                    "\n" + IGNITION if path.name == "hyperflare-recipes" else '\n"Pillow==12.3.0",'
                )
            return ""

        for name in stack.REVISIONS:
            repo = self.base / name
            (repo / ".git").mkdir(parents=True)
            (repo / "pyproject.toml").write_text(fake_git(repo, "show"))
        with patch.object(stack, "git", side_effect=fake_git) as git:
            receipt = stack.audit(self.base, pin=True)
            self.assertEqual(receipt, stack.audit(self.base))
            for name, fixes in stack.FIXES.items():
                for fix in fixes:
                    git.assert_any_call(
                        self.base / name, "merge-base", "--is-ancestor", fix, stack.REVISIONS[name]
                    )
            with self.assertRaisesRegex(ValueError, "repin"):
                stack.audit(self.base, pin=True)
            (self.project / "pyproject.toml").write_text(FLASH)
            with self.assertRaisesRegex(ValueError, "metadata drift"):
                stack.audit(self.base)

    def test_probe_rejects_wrong_console_or_modules(self):
        venv = self.project / ".venv"
        cli = venv / "bin/ignition"
        cli.parent.mkdir(parents=True)
        cli.touch()
        paths = [
            venv / "lib/PIL/__init__.py",
            venv,
            cli,
            self.project / "hyperflare_recipes/__init__.py",
            self.base / "flare/ignition/__init__.py",
            self.base / "flashinfer/flashinfer/__init__.py",
            venv / "lib/flare_heliopause.so",
        ]
        with patch.object(
            stack.subprocess,
            "check_output",
            return_value=json.dumps([stack.PILLOW, *paths], default=str),
        ) as probe:
            stack.verify_environment(self.project, {})
            probe.return_value = json.dumps(["12.3.0", *paths], default=str)
            with self.assertRaisesRegex(ValueError, "Pillow"):
                stack.verify_environment(self.project, {})
            for i in range(len(paths)):
                bad = paths.copy()
                bad[i] = self.old / paths[i].name
                probe.return_value = json.dumps([stack.PILLOW, *bad], default=str)
                with self.assertRaisesRegex(ValueError, "escaped"):
                    stack.verify_environment(self.project, {})
