import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import flare_bench
from decode_bench import acceptance
from flare_arm_evidence import collect, load_pair, CORE_ABIS, WIRE_LAYOUTS
from flare_candidate import RECIPE, load_recipe, inspect_host, blockers, render
from flare_production import validate_pin
from flare_run import prepare_launch, verify_native_arm


def sha(data):
    return hashlib.sha256(data).hexdigest()


class WindowTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.recipe = dict(load_recipe(RECIPE), runtime_root=str(self.root))
        self.stack = self.root / "upstream/s5-stack"
        for name in ("hyperflare-recipes", "flashinfer", "flare"):
            (self.stack / name).mkdir(parents=True)
        self.project = self.stack / "hyperflare-recipes"

    def test_exact_recipes_launch(self):
        common = ["uv", "run", "--no-sync", "ignition"]
        config = str(self.root / "config.toml")
        head = common + [
            "export",
            "glm-5.3-flash",
            "--config",
            config,
            "--ranks",
            "2",
            "--rendezvous",
            "192.168.177.10:29630",
            "--gpus",
            "0",
            "--max-concurrency",
            "4",
            "--prefill-chunk-size",
            "4096",
            "--mtp-draft-tokens",
            "3",
            "--no-mtp-adaptive-verification",
            "--language-model-only",
            "--compile-workers",
            "2",
            "--native-dense-activations",
            "--row-shard-prefill",
            "--row-shard-attention",
        ]
        worker = common + [
            "join",
            "192.168.177.10:29630",
            "--config",
            config,
            "--rank",
            "1",
            "--ranks",
            "2",
        ]
        with patch.dict(os.environ, {"PATH": "/bin"}, clear=True):
            for rank, expected in enumerate([head, worker]):
                self.assertEqual(
                    prepare_launch(self.recipe, rank),
                    (expected, self.project, {"PATH": "/bin", "B12X_W4A16_A4_PREFILL": "1"}),
                )

        vision = dict(self.recipe, vision=True, image_concurrency=1)
        index = head.index("--language-model-only")
        head[index:index+1] = ["--image-concurrency", "1"]
        for rank, expected in enumerate([head, worker]):
            self.assertEqual(prepare_launch(vision, rank)[0], expected)
            self.assertEqual(render(vision, rank)["serve"], render(self.recipe, rank)["serve"])

    def test_lockless_preflight_resolves_local_checkout(self):
        (self.project / "pyproject.toml").write_text(
            '[tool.uv.sources]\nflashinfer-python = {path="../flashinfer", editable=true}\n'
        )
        for name in ("helios", "flare-cli"):
            path = self.stack / "flare" / name
            path.mkdir()
            (path / "Cargo.lock").write_text("version = 4")
        heads = {
            key.replace("_", "-"): self.recipe[key + "_revision"]
            for key in ["flare", "hyperflare_recipes", "flashinfer"]
        }

        def query(cmd):
            if "rev-parse" in cmd:
                return heads[Path(cmd[2]).name]
            return ""

        with (
            patch("flare_candidate.command_output", side_effect=query),
            patch("flare_candidate.incumbent_serving_state", return_value="inactive"),
        ):
            facts = inspect_host(self.recipe, 0)
        facts.update(
            architecture="aarch64",
            disk_free_bytes=300 << 30,
            memory_bytes={"MemFree": 110 << 30, "MemAvailable": 115 << 30},
            tools={},
            native_packages={},
            checkpoint_missing=[],
            gpu_driver="GB10",
        )
        self.assertEqual(facts["resolved_flashinfer_revision"], heads["flashinfer"])
        self.assertEqual(blockers(self.recipe, facts), [])
        self.assertNotIn("--locked", render(self.recipe, 0)["build"][0])
        (self.project / "uv.lock").touch()
        self.assertIn("--locked", render(self.recipe, 0)["build"][0])
        facts["resolved_flashinfer_revision"] = "f" * 40
        self.assertTrue(blockers(self.recipe, facts))
        facts["resolved_flashinfer_revision"] = heads["flashinfer"]
        del facts["lock_sha256"]["helios/Cargo.lock"]
        self.assertTrue(blockers(self.recipe, facts))

    def test_flare_positions_and_overall_use_deltas(self):
        def scrape(n):
            return (
                f'flare_speculative_drafts_total{{depth="1",source="mtp",outcome="offered"}} {100 + 4 * n}\n'
                f'flare_speculative_drafts_total{{depth="1",source="mtp",outcome="accepted"}} {50 + 3 * n}\n'
                f'flare_speculative_drafts_total{{depth="2",source="mtp",outcome="offered"}} {95 + 4 * n}\n'
                f'flare_speculative_drafts_total{{depth="2",source="mtp",outcome="accepted"}} {45 + n}\n'
            )

        self.assertEqual(acceptance(scrape(0), scrape(1))["accept_length"], 2)
        with self.assertRaises(ValueError):
            acceptance(scrape(1), scrape(0))

        def totals(n):
            return (
                scrape(n) + f"flare_accepted_draft_tokens_total {90 + 3 * n}\n"
                f"flare_verification_draft_tokens_total {180 + 6 * n}\n"
                f"flare_draft_request_rounds_total {90 + 3 * n}\n"
                f"flare_verification_request_rounds_total {100 + 4 * n}\n"
            )

        result = acceptance(totals(0), totals(1))
        self.assertEqual(result["drafts"], 3)
        self.assertEqual(result["accept_rate"], 0.5)
        self.assertEqual(result["per_position_acceptance"]["2"]["accept_rate"], 0.25)

    def arm(self):
        meta = {
            "schema": 1,
            "kind": "upstream-binary-refresh",
            "binary_sha256": sha(b"bin"),
            "flare_binary_revision": next(iter(WIRE_LAYOUTS)),
            "patch_path": "patches/a.patch",
            "patch_sha256": sha(b"patch"),
            "lock_sha256": {p + "/Cargo.lock": "a" * 64 for p in ("helios", "flare-cli")},
        }
        raw = json.dumps(meta).encode()
        arm = sha(raw)
        directory = self.root / "native" / arm
        directory.mkdir(parents=True)
        (directory / "manifest.json").write_bytes(raw)
        (directory / "flare").write_bytes(b"bin")
        return arm, directory

    def test_patch_registry_and_production_only_revision(self):
        arm, directory = self.arm()
        (self.root / "patches").mkdir()
        (self.root / "patches/a.patch").write_bytes(b"patch")
        recipe = dict(self.recipe, native_arm=arm)
        for path, digest in [
            ("b.patch", sha(b"patch")),
            ("a.patch", "f" * 64),
            ("a.patch", sha(b"patch")),
        ]:
            entry = {"path": "patches/" + path, "sha256": digest}
            (self.root / "patches/MANIFEST.json").write_text(
                json.dumps({"schema": 1, "patches": [entry]})
            )
            if path == "a.patch" and digest == sha(b"patch"):
                verify_native_arm(recipe, [str(directory / "flare")])
            else:
                with self.assertRaisesRegex(ValueError, "MANIFEST"):
                    verify_native_arm(recipe, [str(directory / "flare")])
        actual = {"native_arm": arm}
        for revision in WIRE_LAYOUTS:
            data = json.dumps(
                dict(actual, status="qualified", flare_binary_revision=revision)
            ).encode()
            pin = {"schema": 1, "decision_sha256": sha(data), "ranks": {"0": actual}}
            if revision == self.recipe["flare_revision"]:
                validate_pin(pin, data, actual, 0, root=self.root)
            else:
                with self.assertRaisesRegex(ValueError, "binary revision"):
                    validate_pin(pin, data, actual, 0, root=self.root)

    def test_074_patch_revision_and_wire(self):
        root = RECIPE.parents[1]
        patches = json.loads((root / "patches/MANIFEST.json").read_bytes())["patches"]
        cap, = [p for p in patches if p["name"] == "flare-074-mixed-prefill-cap"]
        self.assertEqual(cap["status"], "candidate")
        self.assertEqual(WIRE_LAYOUTS[cap["flare_binary_revision"]], 10)
        self.assertEqual(WIRE_LAYOUTS["026d20da3e6e043a0da8268be737b6e416006fba"], 6)

    def test_arm_receipts(self):
        arm, _ = self.arm()
        (self.root / "local").mkdir()
        (self.root / "local/accepted-core.json").write_text(
            json.dumps({"core_id": next(iter(CORE_ABIS))})
        )
        paths = [self.root / "head", self.root / "worker"]
        for rank, path in enumerate(paths):
            evidence = collect(
                self.root, rank, arm, 2, "Node 0", lambda: {"bytes": 4 << 30, "median_GB_s": 230}
            )
            path.write_text(json.dumps(evidence))
        # Exercise the actual CLI through the manifest write, stopping at warmup.
        for paired in (True, False):
            out = self.root / f"bench-{paired}.jsonl"
            argv = [
                "flare_bench.py",
                "--base",
                "http://localhost",
                "--engine",
                "flare",
                "--tokenizer",
                str(paths[0]),
                "--out",
                str(out),
            ]
            if paired:
                argv += ["--arm-evidence", *map(str, paths)]
            with (
                patch.object(sys, "argv", argv),
                patch.object(flare_bench, "vocabulary", return_value=[1]),
                patch.object(flare_bench, "stream", side_effect=RuntimeError("warmup")),
            ):
                with self.assertRaisesRegex(RuntimeError, "warmup"):
                    flare_bench.main()
            manifest = json.loads(out.read_text())["manifest"]
            self.assertEqual(manifest.get("arm_evidence"), load_pair(paths) if paired else None)
        row = load_pair(paths)[0]
        self.assertEqual(
            (row["wire_schema"], row["proxy_abi"], row["relaunches_since_boot"]), (6, 14, 2)
        )
        self.assertEqual(row["device_read"]["median_GB_s"], 230)
        paths[1].write_text(json.dumps(dict(evidence, wire_schema=10)))
        with self.assertRaisesRegex(ValueError, "wire_schema"):
            load_pair(paths)
