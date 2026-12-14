import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from flare_candidate import RECIPE, load_recipe, render, stack_directory
from flare_refresh_stack import LOCK, LOCK_SHA256
from flare_production import fingerprints
from flare_provenance import (
    VISION_FLARE, VISION_PATCH, VISION_SOURCE, export_receipt, sha256,
    verify_export_receipt, verify_plan,
)
from flare_run import prepare_launch, prepare_sources, verify_native_arm


class VisionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.text = dict(load_recipe(RECIPE), runtime_root=str(self.root))
        self.vision = dict(self.text, vision=True, image_concurrency=2,
                           flare_revision=VISION_FLARE,
                           flashinfer_revision="068de258d189fce487505cdfe032e6ab9f052d1c",
                           hyperflare_recipes_revision="d14ddc9c90bb98e4367119d809f8cb51c58a265e")
        project = stack_directory(self.vision) / "hyperflare-recipes"
        project.mkdir(parents=True)
        shutil.copyfile(LOCK, project / "uv.lock")
        self.manifest = self.root / "patches/MANIFEST.json"
        self.manifest.parent.mkdir()
        for path in (VISION_PATCH, "patches/MANIFEST.json"):
            shutil.copyfile(ROOT / path, self.root / path)
        self.digest = sha256(self.root / VISION_PATCH)

    def test_text_default_preserves_plans_and_pins(self):
        for path in RECIPE.parent.glob("flare-glm53*.json"):
            recipe = load_recipe(path)
            old = recipe.copy()
            self.assertIs(old.pop("vision"), False)
            self.assertNotIn("image_concurrency", recipe)
            for rank in (0, 1):
                self.assertEqual(json.dumps(render(old, rank)), json.dumps(render(recipe, rank)))
            self.assertEqual(fingerprints(old, b"core"), fingerprints(recipe, b"core"))
        self.assertNotEqual(fingerprints(self.text, b"core"), fingerprints(self.vision, b"core"))

    def test_reject_invalid_recipes_at_load_and_render(self):
        bad = [dict(self.text, vision=v) for v in (1, "true", None)]
        bad += [dict(self.text, image_concurrency=v) for v in (0, 1, None)]
        bad += [dict(self.vision, image_concurrency=v) for v in (False, True, -1, 0, 5, 1.0, "1", None)]
        bad += [dict(self.text, vision=True), dict(self.vision, native_dense_activations=False)]
        path = self.root / "bad.json"
        for recipe in bad:
            with self.subTest(recipe=recipe):
                path.write_text(json.dumps(recipe))
                with self.assertRaises(ValueError):
                    load_recipe(path)
                with self.assertRaises(ValueError):
                    render(recipe, 1)

    def test_patch_is_isolated_to_vision_on_both_ranks(self):
        project = self.root / "project"
        with prepare_sources(self.text, project, {}) as digest:
            self.assertIsNone(digest)
        with self.assertRaisesRegex(ValueError, "#708"), prepare_sources(
            dict(self.text, vision=True, image_concurrency=1), project, {}
        ):
            self.fail()
        with self.assertRaisesRegex(ValueError, "native arm"):
            verify_native_arm(self.vision, ["flare"])

        # Minimal source with the two upstream call sites, exercised by real git apply.
        source = project / VISION_SOURCE
        source.parent.mkdir(parents=True)
        (project / "hyperflare_recipes/__init__.py").touch()
        lines = ["\n"] * 190 + [
            '                    session=session, name=f"{name}.{prefix}.mlp.{key}",\n',
            '                    activation_mode="auto", bias=original.bias, workspace=projection_workspace)))\n',
            '        self.downsample = _Linear(UnquantizedProjection(scratch.hidden.view(-1, 4096),\n',
        ] + ["\n"] * 8 + [
            '                session=session, name=f"{name}.merger.{key}",\n',
            '                activation_mode="auto", bias=original.bias, workspace=projection_workspace)))\n',
            '        self.capacity = capacity\n',
        ]
        original = "".join(lines)
        patched = original.replace('"auto"', '"a16"')
        catalog = json.loads(self.manifest.read_bytes())
        entry = next(p for p in catalog["patches"] if p["path"] == VISION_PATCH)
        source.write_text(patched)
        entry["patched_sha256"] = sha256(source)
        source.write_text(original)
        entry["source_sha256"] = sha256(source)
        self.manifest.write_text(json.dumps(catalog))
        for rank in (0, 1):
            _, _, env = prepare_launch(self.vision, rank)
            with prepare_sources(self.vision, project, env) as digest:
                self.assertEqual(digest, self.digest)
                overlay = Path(env["PYTHONPATH"].split(os.pathsep)[0])
                self.assertEqual((overlay / VISION_SOURCE).read_text(), patched)
                probe = ["uv", "run", "--offline", "--no-sync", "python", "-c",
                         "from importlib.util import find_spec; "
                         "print(find_spec('hyperflare_recipes.recipes.glm53.vision').origin)"]
                def resolved(child_env):
                    return Path(subprocess.check_output(
                        probe, cwd=project, env=child_env, text=True,
                    ).strip()).resolve()
                self.assertEqual(resolved(env), (overlay / VISION_SOURCE).resolve())
                self.assertEqual(resolved(dict(env, PYTHONSAFEPATH="")), source.resolve())
                self.assertEqual(source.read_text(), original)
            self.assertFalse(overlay.exists())
        source.write_text("drift")
        with self.assertRaisesRegex(ValueError, "before patch"), prepare_sources(self.vision, project, {}):
            self.fail()
        (self.root / VISION_PATCH).write_text("drift")
        with self.assertRaisesRegex(ValueError, "digest"), prepare_sources(self.vision, project, {}):
            self.fail()

    def test_receipt_creation_and_reverification(self):
        core = self.root / "cores/model.safetensors"
        core.parent.mkdir()
        core.write_bytes(b"primary")
        path = self.root / "local/export.json"
        path.parent.mkdir()
        log = self.root / "export.log"
        for recipe, slots, digest in [(self.text, 0, None), (self.vision, 2, self.digest)]:
            plan = dict(repository=recipe["model"], revision=recipe["checkpoint_revision"],
                        tensor_parallel=2, max_concurrency=4, prefill_chunk=4096,
                        context_parallel=True, row_shard_prefill=True, row_shard_attention=True,
                        native_dense_activations=True, image_concurrency=slots,
                        language_model_only=not slots, speculation=dict(draft_tokens=3, adaptive=False))
            log.write_text(json.dumps({"plan": plan}) + f"\nExported cache entry: {core.parent}\n")
            command = prepare_launch(recipe, 0)[0]
            receipt = export_receipt(recipe, command, log, set(), recipes_patch_sha256=digest)
            self.assertEqual(receipt.get("recipes_patch_sha256"), digest)

            def verify(data):
                path.write_text(json.dumps(data))
                verify_export_receipt(recipe, dict(core_primary=str(core), core_primary_sha256=sha256(core),
                                                  export_receipt=str(path), export_receipt_sha256=sha256(path)))

            verify(receipt)
            with self.assertRaisesRegex(ValueError, "patch"):
                export_receipt(recipe, command, log, set(), recipes_patch_sha256="0"*64)
            with self.assertRaisesRegex(ValueError, "patch"):
                verify(dict(receipt, recipes_patch_sha256="0"*64))
            if slots:
                self.assertEqual(receipt["export_lock_sha256"], LOCK_SHA256)
                with self.assertRaisesRegex(ValueError, "lock"):
                    verify(dict(receipt, export_lock_sha256="0"*64))
                with self.assertRaisesRegex(ValueError, "patch"):
                    verify({k: v for k, v in receipt.items() if k != "recipes_patch_sha256"})
            for bad in [dict(plan, image_concurrency=not slots), dict(plan, image_concurrency=1),
                        dict(plan, language_model_only=bool(slots)),
                        {k: v for k, v in plan.items() if k != "image_concurrency"}]:
                with self.assertRaises(ValueError):
                    verify_plan(recipe, bad)
                with self.assertRaises(ValueError):
                    verify(dict(receipt, plan=bad))
            for argv in [command + ["--image-concurrency=1"], command + ["--image-concurrency", "2"],
                         command + ["--language-model-only"], ["--native-dense-activations"],
                         ["--image-concurrency", "1", "--native-dense-activations"]]:
                with self.assertRaisesRegex(ValueError, "argv"):
                    export_receipt(recipe, argv, log, set(), recipes_patch_sha256=digest)
                with self.assertRaisesRegex(ValueError, "argv"):
                    verify(dict(receipt, argv=argv))
