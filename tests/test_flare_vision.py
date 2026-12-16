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
    VISION_FLARE, VISION_PATCH, VISION_SOURCE, export_fixes, export_receipt, sha256,
    verify_export_receipt, verify_plan,
)

FIX_PATCH = "patches/recipes-swiglu-down-benchmark-336.patch"
FI_PATCHES = ("patches/flashinfer-moe-preparation-437-397.patch", "patches/flashinfer-preparation-session-437-397.patch",
              "patches/flashinfer-preparation-types-397.patch", "patches/flashinfer-compiler-external-fingerprint-356.patch",
              "patches/flashinfer-source-dependencies-356.patch")
IGN_PATCH = "patches/flare-roce-load-programs-954.patch"
from flare_run import overlay_module, prepare_launch, prepare_sources, verify_native_arm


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
        for path in (VISION_PATCH, FIX_PATCH, *FI_PATCHES, IGN_PATCH, "patches/MANIFEST.json"):
            shutil.copyfile(ROOT / path, self.root / path)
        self.digest = sha256(self.root / VISION_PATCH)
        self.fixes = [sha256(self.root / path) for path in (FIX_PATCH, *FI_PATCHES, IGN_PATCH)]
        self.refresh_text = dict({k: v for k, v in self.vision.items() if k != "image_concurrency"}, vision=False)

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
        with prepare_sources(self.text, project, {}) as applied:
            self.assertEqual(applied, {})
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
        fi_tree = self.root / "flashinfer"  # project.parent / flashinfer, the editable checkout
        # Stand-in for the venv's editable b12x alias: like upstream's, it roots itself at the
        # flashinfer package that import resolves first.
        alias = self.root / "alias/b12x/__init__.py"
        alias.parent.mkdir(parents=True)
        alias.write_text("import importlib.util; from pathlib import Path\n"
                         "__path__ = [str(Path(importlib.util.find_spec('flashinfer').origin).parent"
                         " / 'experimental' / 'b12x')]\n")
        (fi_tree / "flashinfer").mkdir(parents=True)
        (fi_tree / "flashinfer/__init__.py").touch()
        link = fi_tree / "flashinfer/data/csrc"
        link.parent.mkdir()
        link.symlink_to(self.root / "csrc")
        flare_tree = self.root / "flare"  # project.parent / flare, the editable Ignition checkout
        (flare_tree / "ignition").mkdir(parents=True)
        (flare_tree / "ignition/__init__.py").touch()
        (flare_tree / "flare-cli").mkdir()

        def synthetic(path, base, before, after):
            """Replace an upstream fix with a one-line stand-in exercised by the same real git apply."""
            entry = next(p for p in catalog["patches"] if p["path"] == path)
            target = base / entry["source"]
            target.parent.mkdir(parents=True, exist_ok=True)
            name = entry["source"]
            (self.root / path).write_text(f"--- a/{name}\n+++ b/{name}\n@@ -1 +1 @@\n-{before}\n+{after}\n")
            for text, key in ((after, "patched_sha256"), (before, "source_sha256")):
                target.write_text(text + "\n")
                entry[key] = sha256(target)
            entry["sha256"] = sha256(self.root / path)
            return entry, target

        fix_entry, fix_source = synthetic(FIX_PATCH, project, "BENCHMARK = None", "BENCHMARK = True")
        component = fix_entry["source"]
        fi = [synthetic(path, fi_tree, f"FIX{i} = None", f"FIX{i} = True") for i, path in enumerate(FI_PATCHES)]
        ign, ign_source = synthetic(IGN_PATCH, flare_tree, "ROCE = None", "ROCE = True")
        self.fixes = [e["sha256"] for e in (fix_entry, *(e for e, _ in fi), ign)]
        entry = next(p for p in catalog["patches"] if p["path"] == VISION_PATCH)
        source.write_text(patched)
        entry["patched_sha256"] = sha256(source)
        source.write_text(original)
        entry["source_sha256"] = sha256(source)
        self.manifest.write_text(json.dumps(catalog))
        self.assertEqual([overlay_module(e["source"]) for e, _ in fi],
                         ["b12x.moe.fused_moe._preparation", "b12x.preparation.session", "b12x.preparation.types",
                          "b12x._lib.compiler", "b12x._lib.source_dependencies"])
        self.assertEqual(overlay_module(ign["source"]), "ignition.components.roce._preparation")
        probe = ["uv", "run", "--offline", "--no-sync", "python", "-c",
                 "import sys; from importlib.util import find_spec; "
                 "print('\\n'.join(find_spec(m).origin for m in sys.argv[1:]))",
                 "hyperflare_recipes.recipes.glm53.vision", "b12x.preparation.session", "flashinfer",
                 "ignition.components.roce._preparation", "ignition"]

        def resolved(child_env):
            return [Path(line).resolve() for line in subprocess.check_output(
                probe, cwd=project, env=child_env, text=True).splitlines()]

        unpatched = [source.resolve(), fi[1][1].resolve(), (fi_tree / "flashinfer/__init__.py").resolve(),
                     ign_source.resolve(), (flare_tree / "ignition/__init__.py").resolve()]
        base = dict(os.environ, PYTHONPATH=os.pathsep.join((str(fi_tree), str(alias.parent.parent), str(flare_tree))))
        self.assertEqual(resolved(dict(base, PYTHONPATH=base["PYTHONPATH"] + os.pathsep + str(project))), unpatched)
        def overlays(env):
            fi_root, rec, ign_root, *rest = env["PYTHONPATH"].split(os.pathsep)
            self.assertEqual(os.pathsep.join(rest), base["PYTHONPATH"])
            for root, name in ((fi_root, "flashinfer"), (ign_root, "ignition")):
                self.assertEqual(Path(root).parent, self.root / "local/export-overlay")
                self.assertTrue(Path(root).name.startswith(f"{name}-"))
                stable.add(root)
            return Path(fi_root), Path(rec), Path(ign_root)

        stable = set()
        for rank in (0, 1):
            _, _, env = prepare_launch(self.vision, rank)
            env = dict(env, PYTHONPATH=base["PYTHONPATH"])
            with prepare_sources(self.vision, project, env) as applied:
                self.assertEqual(applied, dict(recipes_patch_sha256=self.digest, export_fixes_sha256=self.fixes))
                fi_root, overlay, ign_root = overlays(env)
                self.assertEqual((ign_root / ign["source"]).read_text(), "ROCE = True\n")
                self.assertEqual(ign_source.read_text(), "ROCE = None\n")
                # binary() finds flare at <checkout>/flare-cli when it is not on PATH.
                self.assertEqual(os.readlink(ign_root / "flare-cli"), str(flare_tree / "flare-cli"))
                self.assertEqual((overlay / VISION_SOURCE).read_text(), patched)
                self.assertEqual((overlay / component).read_text(), "BENCHMARK = True\n")
                for i, (e, target) in enumerate(fi):
                    self.assertEqual((fi_root / e["source"]).read_text(), f"FIX{i} = True\n")
                    self.assertEqual(target.read_text(), f"FIX{i} = None\n")
                self.assertTrue((fi_root / "flashinfer/data/csrc").is_symlink())
                self.assertEqual(os.readlink(fi_root / "flashinfer/data/csrc"), str(self.root / "csrc"))
                self.assertEqual(resolved(env), [(overlay / VISION_SOURCE).resolve(),
                                                 (fi_root / fi[1][0]["source"]).resolve(),
                                                 (fi_root / "flashinfer/__init__.py").resolve(),
                                                 (ign_root / ign["source"]).resolve(),
                                                 (ign_root / "ignition/__init__.py").resolve()])
                self.assertEqual(resolved(dict(env, PYTHONSAFEPATH="", PYTHONPATH=os.pathsep.join(
                    (str(project), base["PYTHONPATH"]))))[0], source.resolve())
                self.assertEqual(source.read_text(), original)
                self.assertEqual(fix_source.read_text(), "BENCHMARK = None\n")
            self.assertFalse(overlay.exists())
            self.assertFalse(fi_root.exists())
            self.assertFalse(ign_root.exists())
            _, _, env = prepare_launch(self.refresh_text, rank)
            env = dict(env, PYTHONPATH=base["PYTHONPATH"])
            # A copy left by a killed export is replaced, not reused.
            (fi_root / "flashinfer").mkdir(parents=True)
            (fi_root / "stale").touch()
            (ign_root / "ignition").mkdir(parents=True)
            (ign_root / "stale").touch()
            with prepare_sources(self.refresh_text, project, env) as applied:
                self.assertEqual(applied, dict(export_fixes_sha256=self.fixes))
                fi_root, overlay, ign_root = overlays(env)
                self.assertFalse((fi_root / "stale").exists())
                self.assertFalse((ign_root / "stale").exists())
                self.assertEqual((ign_root / ign["source"]).read_text(), "ROCE = True\n")
                self.assertEqual((overlay / component).read_text(), "BENCHMARK = True\n")
                self.assertEqual((overlay / VISION_SOURCE).read_text(), original)
                self.assertEqual((fi_root / fi[0][0]["source"]).read_text(), "FIX0 = True\n")
        # T, V and every rank share one FlashInfer and one Ignition path, so caches keyed on them are reused.
        self.assertEqual(len(stable), 2)
        fi[0][1].write_text("drift")
        with self.assertRaisesRegex(ValueError, "before patch"), prepare_sources(self.refresh_text, project, {}):
            self.fail()
        fi[0][1].write_text("FIX0 = None\n")
        fix_source.write_text("drift")
        with self.assertRaisesRegex(ValueError, "before patch"), prepare_sources(self.refresh_text, project, {}):
            self.fail()
        # A stale, emptied or extended catalog fails closed instead of exporting without the fix.
        for patches in ([p for p in catalog["patches"] if p is not fix_entry],
                        catalog["patches"] + [dict(fix_entry, path=VISION_PATCH)],
                        [dict(p, status="candidate") if p is fix_entry else p for p in catalog["patches"]],
                        [p for p in catalog["patches"] if p is not fi[1][0]],
                        [dict(p, hyperflare_recipes_revision=p["flashinfer_revision"]) if p is fi[0][0] else p
                         for p in catalog["patches"]],
                        [{k: v for k, v in p.items() if k != "flashinfer_revision"} | {
                            "hyperflare_recipes_revision": self.vision["hyperflare_recipes_revision"]}
                         if p is fi[0][0] else p for p in catalog["patches"]],
                        [fi[1][0] if p is fi[0][0] else fi[0][0] if p is fi[1][0] else p
                         for p in catalog["patches"]],
                        [p for p in catalog["patches"] if p is not ign],
                        [{k: v for k, v in p.items() if k != "flare_revision"} | {
                            "flashinfer_revision": self.vision["flashinfer_revision"]}
                         if p is ign else p for p in catalog["patches"]]):
            self.manifest.write_text(json.dumps(dict(catalog, patches=patches)))
            with self.assertRaisesRegex(ValueError, "reviewed set"):
                export_fixes(self.refresh_text)
        self.manifest.write_text(json.dumps(dict(catalog, patches=[
            dict(p, flashinfer_revision="0" * 40) if p is fi[0][0] else p for p in catalog["patches"]])))
        with self.assertRaisesRegex(ValueError, "pin or digest"):
            export_fixes(self.refresh_text)
        self.manifest.write_text(json.dumps(dict(catalog, patches=[
            dict(p, flare_revision="0" * 40) if p is ign else p for p in catalog["patches"]])))
        with self.assertRaisesRegex(ValueError, "pin or digest"):
            export_fixes(self.refresh_text)
        self.manifest.write_text(json.dumps(catalog))
        ign_source.write_text("drift")
        with self.assertRaisesRegex(ValueError, "before patch"), prepare_sources(self.refresh_text, project, {}):
            self.fail()
        ign_source.write_text("ROCE = None\n")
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
        for recipe, slots, digest, fixes in [(self.text, 0, None, []), (self.refresh_text, 0, None, self.fixes),
                                             (self.vision, 2, self.digest, self.fixes)]:
            plan = dict(repository=recipe["model"], revision=recipe["checkpoint_revision"],
                        tensor_parallel=2, max_concurrency=4, prefill_chunk=4096,
                        context_parallel=True, row_shard_prefill=True, row_shard_attention=True,
                        native_dense_activations=True, image_concurrency=slots,
                        language_model_only=not slots, speculation=dict(draft_tokens=3, adaptive=False))
            log.write_text(json.dumps({"plan": plan}) + f"\nExported cache entry: {core.parent}\n")
            command = prepare_launch(recipe, 0)[0]
            receipt = export_receipt(recipe, command, log, set(), recipes_patch_sha256=digest,
                                     export_fixes_sha256=fixes)
            self.assertEqual(receipt.get("recipes_patch_sha256"), digest)
            self.assertEqual(receipt.get("export_fixes_sha256", []), fixes)

            def verify(data):
                path.write_text(json.dumps(data))
                verify_export_receipt(recipe, dict(core_primary=str(core), core_primary_sha256=sha256(core),
                                                  export_receipt=str(path), export_receipt_sha256=sha256(path)))

            verify(receipt)
            with self.assertRaisesRegex(ValueError, "fixes"):
                export_receipt(recipe, command, log, set(), recipes_patch_sha256=digest,
                               export_fixes_sha256=[] if fixes else ["0"*64])
            for bad in ([], ["0"*64]):
                with self.assertRaisesRegex(ValueError, "fixes"):
                    verify(dict(receipt, export_fixes_sha256=bad))
            if fixes:
                with self.assertRaisesRegex(ValueError, "fixes"):
                    verify({k: v for k, v in receipt.items() if k != "export_fixes_sha256"})
            with self.assertRaisesRegex(ValueError, "patch"):
                export_receipt(recipe, command, log, set(), recipes_patch_sha256="0"*64,
                               export_fixes_sha256=fixes)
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
                    export_receipt(recipe, argv, log, set(), recipes_patch_sha256=digest,
                                   export_fixes_sha256=fixes)
                with self.assertRaisesRegex(ValueError, "argv"):
                    verify(dict(receipt, argv=argv))
