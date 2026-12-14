import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import flare_refresh_stack as stack
from flare_candidate import RECIPE, blockers, inspect_host, load_recipe, stack_directory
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

    def test_pinned_index_and_hub_layouts(self):
        hub = self.root / "hub"
        repo = hub / "models--nvidia--GLM-5.3-Flash-FP4-Local"
        snapshot = repo / "snapshots" / stack.CHECKPOINT
        (snapshot / "tensors").mkdir(parents=True)
        (repo / "blobs").mkdir()
        shared = hub / "blobs/aa" / ("a" * 64)
        shared.parent.mkdir(parents=True)
        shared.write_bytes(b"shard")
        (repo / "blobs/weight").symlink_to(shared)
        (snapshot / "model.safetensors").symlink_to(repo / "blobs/weight")
        (snapshot / "tensors/native-QB.safetensors").write_bytes(b"native")
        expected = {"weight": "model.safetensors", "native": "tensors/native-QB.safetensors"}
        data = json.dumps({"weight_map": expected}).encode()
        index = repo / "blobs/index"
        index.write_bytes(data)
        (snapshot / "model.safetensors.index.json").symlink_to(index)
        with (
            patch.object(stack, "INDEX_SIZE", len(data)),
            patch.object(stack, "INDEX_SHA256", hashlib.sha256(data).hexdigest()),
        ):
            self.assertEqual(stack.verified_weight_map(snapshot), expected)
            shared.unlink()
            outside = self.root / "elsewhere"
            outside.write_bytes(b"outside")
            shared.symlink_to(outside)
            with self.assertRaisesRegex(ValueError, "outside"):
                stack.verified_weight_map(snapshot)
            index.write_bytes(b"!" * len(data))
            with self.assertRaisesRegex(ValueError, "digest"):
                stack.verified_weight_map(snapshot)
            index.write_bytes(b"!")
            with self.assertRaisesRegex(ValueError, "size"):
                stack.verified_weight_map(snapshot)

    def test_missing_stack_and_invalid_index_block_preflight(self):
        recipe = self.refresh | {"hub_cache": str(self.root)}
        snapshot = (
            self.root
            / "models--nvidia--GLM-5.3-Flash-FP4-Local/snapshots"
            / stack.CHECKPOINT
        )
        snapshot.mkdir(parents=True)
        (snapshot / "model.safetensors.index.json").write_bytes(b"bad")
        with (
            patch("flare_candidate.command_output", return_value=None),
            patch("flare_candidate.incumbent_serving_state", return_value="inactive"),
        ):
            facts = inspect_host(recipe, 0)
        errors = blockers(recipe, facts)
        self.assertEqual(len(facts["inspection_errors"]), 2)
        self.assertTrue(any("checkpoint verification failed" in msg for msg in errors))
        self.assertTrue(any("export stack verification failed" in msg for msg in errors))

    def test_refreshed_checkpoint_cannot_float(self):
        with self.assertRaisesRegex(ValueError, "checkpoint"):
            stack_directory(dict(self.refresh, checkpoint_revision="0" * 40))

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
