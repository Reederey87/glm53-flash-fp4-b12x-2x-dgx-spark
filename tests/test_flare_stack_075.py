"""The v0.7.5 export stack: release selection, its single overlay fix, its vision patch and its serving arm."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from flare_candidate import RECIPE, load_recipe, reviewed_stack, stack_directory
import flare_refresh_stack as stack
from flare_provenance import EXPORT_FIXES_BY_FLARE, V075_FLARE, VISION_PATCHES, export_fixes, vision_patch
from flare_run import verify_native_arm

V075 = stack.RELEASES[V075_FLARE]
IGN_075 = "patches/stack-075/flare-roce-load-programs-954.patch"
A16_075 = "patches/stack-075/recipes-glm53-vision-a16.patch"
CAP_075 = "patches/stack-075/flare-mixed-prefill-cap.patch"
CAP_078 = "patches/flare-078-mixed-prefill-cap.patch"


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Stack075Tests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        pins = V075["revisions"]
        self.text = dict(load_recipe(RECIPE), runtime_root=str(self.root), vision=False,
                         flare_revision=pins["flare"], flashinfer_revision=pins["flashinfer"],
                         hyperflare_recipes_revision=pins["hyperflare-recipes"])
        self.vision = dict(self.text, vision=True, image_concurrency=1)
        (self.root / "patches/stack-075").mkdir(parents=True)
        for path in json.loads((ROOT / "patches/MANIFEST.json").read_bytes())["patches"]:
            if (ROOT / path["path"]).is_file():
                (self.root / path["path"]).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / path["path"], self.root / path["path"])
        shutil.copyfile(ROOT / "patches/MANIFEST.json", self.root / "patches/MANIFEST.json")

    def test_release_selection_and_pins(self):
        self.assertTrue(reviewed_stack(self.text))
        self.assertEqual(stack_directory(self.text), self.root / "upstream/stack-075")
        self.assertEqual(stack.release_for_directory(Path("/x/stack-075")), V075)
        with self.assertRaisesRegex(ValueError, "reviewed stack directory"):
            stack.release_for_directory(Path("/x/stack-076"))
        for key in ("flashinfer_revision", "hyperflare_recipes_revision"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "reviewed"):
                stack.validate_recipe(dict(self.text, **{key: "0" * 40}))
        with self.assertRaisesRegex(ValueError, "no reviewed export stack"):
            stack.validate_recipe(dict(self.text, flare_revision="0" * 40))
        # Every pin and ancestor is a full commit id; v0.7.4 names stay bound to v0.7.4.
        for name, revision in V075["revisions"].items():
            self.assertRegex(revision, "^[0-9a-f]{40}$")
            for fix in V075["fixes"][name]:
                self.assertRegex(fix, "^[0-9a-f]{40}$")
            self.assertLessEqual(set(stack.FIXES[name]), set(V075["fixes"][name]))
        self.assertEqual(stack.RELEASE_DIR, "stack-074")

    def test_lock_is_exact_local_and_reviewed(self):
        contents = stack.verified_lock(V075["lock"], V075["lock_sha256"])
        stack.check_lock(contents.decode())
        with self.assertRaisesRegex(ValueError, "lock drift"):
            stack.verified_lock(V075["lock"], stack.LOCK_SHA256)
        # The GPU toolchain is unchanged from the v0.7.4 export lock.
        versions = lambda path: {p["name"]: p.get("version") for p in tomllib.loads(Path(path).read_text())["package"]}
        old, new = versions(stack.LOCK), versions(V075["lock"])
        for name in ("torch", "nvidia-cutlass-dsl", "triton", "cuda-python", "pillow"):
            self.assertEqual(old[name], new[name], name)

    def test_only_unmerged_954_overlays_the_v075_export(self):
        fixes = export_fixes(self.text)
        self.assertEqual([p["path"] for p in fixes], [IGN_075])
        self.assertEqual(fixes[0]["flare_revision"], V075_FLARE)
        self.assertEqual(fixes[0]["sha256"], digest(self.root / IGN_075))
        self.assertEqual(export_fixes(self.vision), fixes)
        # The v0.7.4 fixes stay in the catalog without applying to v0.7.5, and vice versa.
        self.assertEqual(len(export_fixes(dict(self.text, **{
            "flare_revision": stack.REVISIONS["flare"], "flashinfer_revision": stack.REVISIONS["flashinfer"],
            "hyperflare_recipes_revision": stack.REVISIONS["hyperflare-recipes"]}))), 7)
        manifest = self.root / "patches/MANIFEST.json"
        catalog = json.loads(manifest.read_bytes())
        entry = next(p for p in catalog["patches"] if p["path"] == IGN_075)
        for patches in ([p for p in catalog["patches"] if p is not entry],
                        catalog["patches"] + [dict(entry, path="patches/stack-075/unreviewed.patch")],
                        [dict(p, status="candidate") if p is entry else p for p in catalog["patches"]]):
            manifest.write_text(json.dumps(dict(catalog, patches=patches)))
            with self.assertRaisesRegex(ValueError, "reviewed set"):
                export_fixes(self.text)
        manifest.write_text(json.dumps(dict(catalog, patches=[
            dict(p, flare_revision=stack.REVISIONS["flare"]) if p is entry else p for p in catalog["patches"]])))
        with self.assertRaisesRegex(ValueError, "reviewed set"):
            export_fixes(self.text)

    def test_vision_patch_is_bound_to_the_v075_recipes_pin(self):
        self.assertIsNone(vision_patch(self.text))
        entry = vision_patch(self.vision)
        self.assertEqual(entry["path"], A16_075)
        self.assertEqual(VISION_PATCHES[V075_FLARE], A16_075)
        self.assertEqual(digest(self.root / A16_075), digest(ROOT / "patches/recipes-glm53-vision-a16.patch"))
        manifest = self.root / "patches/MANIFEST.json"
        catalog = json.loads(manifest.read_bytes())
        manifest.write_text(json.dumps(dict(catalog, patches=[
            dict(p, hyperflare_recipes_revision=stack.REVISIONS["hyperflare-recipes"]) if p["path"] == A16_075 else p
            for p in catalog["patches"]])))
        with self.assertRaisesRegex(ValueError, "vision patch"):
            vision_patch(self.vision)

    def test_catalog_drift_in_any_release_fails_closed(self):
        manifest = self.root / "patches/MANIFEST.json"
        catalog = json.loads(manifest.read_bytes())
        old954 = next(p for p in catalog["patches"] if p["path"] == "patches/flare-roce-load-programs-954.patch")
        own = next(p for p in catalog["patches"] if p["path"] == IGN_075)
        for patches in (
                # A v0.7.4 fix repinned to the v0.7.5 exporter, a wrong source, or a listed-twice entry.
                [dict(p, flare_revision=V075_FLARE) if p is old954 else p for p in catalog["patches"]],
                [dict(p, source="ignition/other.py") if p is old954 else p for p in catalog["patches"]],
                catalog["patches"] + [own],
                # Malformed entries get the same diagnostic.
                [{k: v for k, v in p.items() if k != "path"} if p is own else p for p in catalog["patches"]],
                [{k: v for k, v in p.items() if k != "source"} if p is own else p for p in catalog["patches"]]):
            manifest.write_text(json.dumps(dict(catalog, patches=patches)))
            with self.assertRaisesRegex(ValueError, "reviewed set"):
                export_fixes(self.text)
        # The production catalog holds stack-074 only; it stays valid for a v0.7.4 export.
        manifest.write_text(json.dumps(dict(catalog, patches=[
            p for p in catalog["patches"] if not p["path"].startswith("patches/stack-075/")])))
        v074 = dict(self.text, flare_revision=stack.REVISIONS["flare"], flashinfer_revision=stack.REVISIONS["flashinfer"],
                    hyperflare_recipes_revision=stack.REVISIONS["hyperflare-recipes"])
        self.assertEqual(len(export_fixes(v074)), 7)
        with self.assertRaisesRegex(ValueError, "reviewed set"):
            export_fixes(self.text)

    def test_patches_apply_to_the_pinned_upstream_sources(self):
        """Real git apply of each overlay to the pinned upstream bytes, from sibling checkouts when present."""
        trees = {IGN_075: (ROOT.parent / "hyperflare-inference", V075["revisions"]["flare"],
                           "ignition/components/roce/_preparation.py"),
                 A16_075: (ROOT.parent / "hyperflare-recipes", V075["revisions"]["hyperflare-recipes"],
                           "hyperflare_recipes/recipes/glm53/vision.py")}
        catalog = {p["path"]: p for p in json.loads((ROOT / "patches/MANIFEST.json").read_bytes())["patches"]}
        work = self.root / "apply"
        for path, (tree, revision, source) in trees.items():
            if not (tree / ".git").exists():
                self.skipTest(f"pinned upstream checkout unavailable: {tree.name}")
            shown = subprocess.run(["git", "-C", str(tree), "show", f"{revision}:{source}"],
                                   capture_output=True, check=True)
            entry = catalog[path]
            with self.subTest(path=path):
                self.assertEqual(entry.get("source", source), source)
                shutil.rmtree(work, ignore_errors=True)
                (work / source).parent.mkdir(parents=True)
                (work / source).write_bytes(shown.stdout)
                self.assertEqual(digest(work / source), entry["source_sha256"])
                patch = (ROOT / path).read_bytes()
                self.assertEqual(hashlib.sha256(patch).hexdigest(), entry["sha256"])
                subprocess.run(["git", "apply", "--whitespace=error", "-"], cwd=work, input=patch, check=True)
                self.assertEqual(digest(work / source), entry["patched_sha256"])
                # Damaged context no longer applies: drop the first non-blank context line the patch needs.
                hunks = patch[patch.index(b"\n@@"):].splitlines(keepends=True)
                removed = next(line[1:] for line in hunks if line[:1] in b" -" and line[1:].strip())
                self.assertIn(removed, shown.stdout)
                (work / source).write_bytes(shown.stdout.replace(removed, b"", 1))
                self.assertNotEqual(subprocess.run(["git", "apply", "--check", "-"], cwd=work, input=patch,
                                                   capture_output=True).returncode, 0)

    def test_cap_patch_and_serving_arm_revision(self):
        catalog = {p["path"]: p for p in json.loads((ROOT / "patches/MANIFEST.json").read_bytes())["patches"]}
        self.assertEqual(digest(ROOT / CAP_075), digest(ROOT / "patches/flare-075-mixed-prefill-cap.patch"))
        self.assertEqual(catalog[CAP_075]["flare_binary_revision"], V075_FLARE)
        self.assertEqual(catalog[CAP_075]["sha256"], digest(ROOT / CAP_075))
        build = (ROOT / "scripts/flare_build_binary_arm.sh").read_text()
        self.assertIn("stack-075/flare-mixed-prefill-cap", build)
        # A v0.7.5 vision export needs a native arm built from the exporter revision itself.
        arm_dir = self.root / "native"
        arm_dir.mkdir()

        def arm(revision):
            binary = b"flare-" + revision.encode()
            manifest = json.dumps({
                "schema": 1, "kind": "upstream-binary-refresh", "flare_binary_revision": revision,
                "binary_sha256": hashlib.sha256(binary).hexdigest(),
                "lock_sha256": {"helios/Cargo.lock": "a" * 64, "flare-cli/Cargo.lock": "b" * 64},
                "patch_path": CAP_075, "patch_sha256": digest(ROOT / CAP_075),
                "supports_mixed_prefill_cap": True}).encode()
            name = hashlib.sha256(manifest).hexdigest()
            (arm_dir / name).mkdir()
            (arm_dir / name / "manifest.json").write_bytes(manifest)
            (arm_dir / name / "flare").write_bytes(binary)
            return name, str(arm_dir / name / "flare")

        good, good_bin = arm(V075_FLARE)
        verify_native_arm(dict(self.vision, native_arm=good), [good_bin])
        old, old_bin = arm(stack.REVISIONS["flare"])
        with self.assertRaisesRegex(ValueError, "exporter revision"):
            verify_native_arm(dict(self.vision, native_arm=old), [old_bin])
        with self.assertRaisesRegex(ValueError, "exporter revision"):
            verify_native_arm(dict(self.vision, native_arm="upstream"), ["flare"])

        # Council D2: a stock v0.7.8 binary, or one with the reviewed v0.7.8 cap port (owner 2026-12-22), may serve the
        # v0.7.5 export; an unreviewed binary or any other patch may not.
        def stock(revision, **extra):
            binary = b"stock-" + revision.encode()
            manifest = json.dumps({
                "schema": 1, "kind": "upstream-binary-refresh", "flare_binary_revision": revision,
                "binary_sha256": hashlib.sha256(binary).hexdigest(),
                "lock_sha256": {"helios/Cargo.lock": "a" * 64, "flare-cli/Cargo.lock": "b" * 64}, **extra}).encode()
            name = hashlib.sha256(manifest).hexdigest()
            (arm_dir / name).mkdir()
            (arm_dir / name / "manifest.json").write_bytes(manifest)
            (arm_dir / name / "flare").write_bytes(binary)
            return name, str(arm_dir / name / "flare")

        v078 = "4c89a8c92da7b4f54bf927141b76bcf8487c9c3d"
        paired, paired_bin = stock(v078)
        verify_native_arm(dict(self.vision, native_arm=paired), [paired_bin])
        unreviewed, unreviewed_bin = stock("305cd673" + "0" * 32)
        with self.assertRaisesRegex(ValueError, "exporter revision"):
            verify_native_arm(dict(self.vision, native_arm=unreviewed), [unreviewed_bin])
        patched, patched_bin = stock(v078, patch_path=CAP_075, patch_sha256=digest(ROOT / CAP_075),
                                     supports_mixed_prefill_cap=True)
        with self.assertRaisesRegex(ValueError, "exporter revision"):
            verify_native_arm(dict(self.vision, native_arm=patched), [patched_bin])
        capped, capped_bin = stock(v078, patch_path=CAP_078, patch_sha256=digest(ROOT / CAP_078),
                                   supports_mixed_prefill_cap=True)
        verify_native_arm(dict(self.vision, native_arm=capped, scheduler_mixed_prefill_max_tokens=512), [capped_bin])
        # The cap port belongs to v0.7.8 only, its bytes must match MANIFEST.json, and it may carry nothing else.
        for extra in (dict(flare_binary_revision="305cd673" + "0" * 32),
                      dict(patch_sha256="0" * 64),
                      dict(supports_mixed_prefill_cap=None),
                      dict(trace_patch_sha256="0" * 64),
                      dict(trace_schema=1)):
            fields = dict(flare_binary_revision=v078, patch_path=CAP_078, patch_sha256=digest(ROOT / CAP_078),
                          supports_mixed_prefill_cap=True)
            fields.update(extra)
            rev = fields.pop("flare_binary_revision")
            bad, bad_bin = stock(rev, **fields)
            with self.assertRaisesRegex(ValueError, "exporter revision|digest mismatch"):
                verify_native_arm(dict(self.vision, native_arm=bad, scheduler_mixed_prefill_max_tokens=512), [bad_bin])
        # A manifest that only claims cap support is not stock either.
        claims, claims_bin = stock(v078, supports_mixed_prefill_cap=True)
        with self.assertRaisesRegex(ValueError, "exporter revision"):
            verify_native_arm(dict(self.vision, native_arm=claims), [claims_bin])
        # A patch or capability field set to null is still a patch field: presence decides, not the value.
        for field in ("patch_path", "patch_sha256", "trace_patch_sha256", "trace_schema", "supports_mixed_prefill_cap"):
            nulled, nulled_bin = stock(v078, **{field: None})
            with self.assertRaisesRegex(ValueError, "exporter revision"):
                verify_native_arm(dict(self.vision, native_arm=nulled), [nulled_bin])
        # The stock pairing has no cap: a capped recipe is refused.
        with self.assertRaisesRegex(ValueError, "mixed prefill cap"):
            verify_native_arm(dict(self.vision, native_arm=paired, scheduler_mixed_prefill_max_tokens=512), [paired_bin])
        # A v0.7.5 cap entry must name its binary revision explicitly.
        manifest = self.root / "patches/MANIFEST.json"
        catalog = json.loads(manifest.read_bytes())
        manifest.write_text(json.dumps(dict(catalog, patches=[
            {k: v for k, v in p.items() if k != "flare_binary_revision"} if p["path"] == CAP_075 else p
            for p in catalog["patches"]])))
        with self.assertRaisesRegex(ValueError, "differs from MANIFEST"):
            verify_native_arm(dict(self.vision, native_arm=good), [good_bin])


if __name__ == "__main__":
    unittest.main()
