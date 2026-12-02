"""Tests for TODO §7 kit modularization: strict config schema, golden argv, drift checker, manifests, docs."""
import hashlib
import json
from pathlib import Path
import re
import sys
import unittest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

from flare_candidate import RECIPE, load_recipe, render
from flare_config import ALLOWED_ENV_KEYS, apply_env_ledger, parse_env_ledger
from flare_drift_check import compare_digests, parse_sha256sum_output


class StrictConfigSchemaTests(unittest.TestCase):
    def setUp(self):
        self.recipe = load_recipe(RECIPE)

    def test_unknown_flare_key_refused_by_name(self):
        with self.assertRaisesRegex(ValueError, "unknown Flare serving config key.*FLARE_TYPO_KNOB"):
            parse_env_ledger("FLARE_SCHEDULER_POLICY=balanced\nFLARE_TYPO_KNOB=1\n")

    def test_legacy_non_flare_ledger_keys_tolerated(self):
        ledger = "# comment\nROLLBACK_UNIT=vllm-b12x.service\nFLARE_REVISION=5a4e8679\nFLARE_SERVE_RESERVE_GIB=4\n"
        parsed = parse_env_ledger(ledger)
        self.assertEqual(parsed, {"FLARE_SERVE_RESERVE_GIB": "4"})

    def test_last_wins_and_unset_semantics(self):
        ledger = "\n".join([
            "FLARE_SCHEDULER_POLICY=latency",
            "FLARE_SCHEDULER_POLICY=balanced",
            "FLARE_PREFIX_CACHE_DISK=/home/nvidia/b12x-flare/prefix-cache",
            "FLARE_PREFIX_CACHE_DISK_LIMIT=200G",
            "FLARE_PREFIX_CACHE_MEMORY=0",
            "FLARE_PREFIX_CACHE_MAX_AGE=168h",
            "FLARE_LOSSLESS_KV_COMPRESSION=cpu",
            "FLARE_MTP_ADAPTIVE_VERIFICATION=false",
        ])
        eff = apply_env_ledger(self.recipe, ledger)
        self.assertEqual(eff["scheduler_policy"], "balanced")
        self.assertEqual(eff["prefix_cache_disk"], "/home/nvidia/b12x-flare/prefix-cache")
        self.assertEqual(eff["prefix_cache_disk_limit"], "200G")
        self.assertEqual(eff["prefix_cache_max_age"], "168h")
        self.assertEqual(eff["lossless_kv_compression"], "cpu")
        self.assertIs(eff["mtp_adaptive_verification"], False)

        # Unsetting disk cache clears dependent limit/memory/max_age
        off = apply_env_ledger(self.recipe, ledger + "\nFLARE_PREFIX_CACHE_DISK=off\nFLARE_LOSSLESS_KV_COMPRESSION=off\n")
        self.assertNotIn("prefix_cache_disk", off)
        self.assertNotIn("prefix_cache_disk_limit", off)
        self.assertNotIn("lossless_kv_compression", off)

        # Decode-aware mixed prefill cap knob validation
        capped = apply_env_ledger(self.recipe, ledger + "\nFLARE_SCHEDULER_MIXED_PREFILL_MAX_TOKENS=512\n")
        self.assertEqual(capped["scheduler_mixed_prefill_max_tokens"], 512)
        uncapped = apply_env_ledger(self.recipe, ledger + "\nFLARE_SCHEDULER_MIXED_PREFILL_MAX_TOKENS=512\nFLARE_SCHEDULER_MIXED_PREFILL_MAX_TOKENS=off\n")
        self.assertNotIn("scheduler_mixed_prefill_max_tokens", uncapped)
        with self.assertRaisesRegex(ValueError, "prefill_chunk"):
            apply_env_ledger(self.recipe, "FLARE_SCHEDULER_MIXED_PREFILL_MAX_TOKENS=8192\n")

    def test_golden_production_serve_argv_byte_identical(self):
        arm = "39eaeabdfa11c7c9e7db3bfb196a0ecfbc59ba231044d1f68fbd36e43b9b4580"
        core = "/home/nvidia/b12x-flare/cores/models/nvidia_2FGLM-5.3-Flash-FP4-Local/gb10-tp2-202612020015/model.safetensors"
        ledger = "\n".join([
            f"FLARE_NATIVE_ARM={arm}",
            "FLARE_SCHEDULER_POLICY=balanced",
            "FLARE_SERVE_RESERVE_GIB=4",
            "FLARE_PREFIX_CACHE_DISK=/home/nvidia/b12x-flare/prefix-cache",
            "FLARE_PREFIX_CACHE_DISK_LIMIT=200G",
            "FLARE_PREFIX_CACHE_MEMORY=0",
            "FLARE_PREFIX_CACHE_MAX_AGE=168h",
            "FLARE_LOSSLESS_KV_COMPRESSION=cpu",
        ])
        eff = apply_env_ledger(self.recipe, ledger)
        actual = render(eff, 0, core=core)["serve"]
        expected = [
            f"/home/nvidia/b12x-flare/native/{arm}/flare",
            "run",
            core,
            "--rank", "0",
            "--rendezvous", "192.168.177.10:29800",
            "--gpus", "0",
            "--host", "127.0.0.1",
            "--port", "8001",
            "--served-model-name", "nvidia/GLM-5.3-Flash-FP4-Local",
            "--max-concurrency", "4",
            "--mtp-draft-tokens", "3",
            "--no-mtp-adaptive-verification",
            "--memory-limit", "-4G",
            "--kv-cache-limit", "memory",
            "--core-cache", "/home/nvidia/b12x-flare/cores",
            "--publisher-keys", "/home/nvidia/b12x-flare/development-publisher.json",
            "--trust-store", "/home/nvidia/b12x-flare/trust.toml",
            "--verify-weights",
            "--scheduler-policy", "balanced",
            "--prefix-cache-disk", "/home/nvidia/b12x-flare/prefix-cache",
            "--prefix-cache-memory", "0",
            "--prefix-cache-disk-limit", "200G",
            "--prefix-cache-max-age", "168h",
            "--lossless-kv-compression", "cpu",
        ]
        self.assertEqual(actual, expected)
        self.assertIn("FLARE_MTP_ADAPTIVE_VERIFICATION", ALLOWED_ENV_KEYS)


class DriftCheckerTests(unittest.TestCase):
    def test_parse_and_compare_parity_drift_missing(self):
        raw = "aaa111  /home/nvidia/b12x-flare/scripts/a.py\nbbb222 */home/nvidia/b12x-flare/scripts/b.py\n"
        parsed = parse_sha256sum_output(raw, "/home/nvidia/b12x-flare")
        self.assertEqual(parsed, {"scripts/a.py": "aaa111", "scripts/b.py": "bbb222"})

        local = {"scripts/a.py": "aaa111", "scripts/b.py": "bbb222"}
        ok = compare_digests(local, {"head": dict(local), "worker": dict(local)})
        self.assertTrue(ok["in_sync"])
        self.assertEqual(ok["matched_count"], 2)

        drift = compare_digests(local, {"head": dict(local), "worker": {"scripts/a.py": "aaa111", "scripts/b.py": "zzz999"}})
        self.assertFalse(drift["in_sync"])
        self.assertEqual([r["file"] for r in drift["drifted"]], ["scripts/b.py"])

        miss = compare_digests(local, {"head": {"scripts/a.py": "aaa111"}, "worker": dict(local)})
        self.assertFalse(miss["in_sync"])
        self.assertEqual([r["file"] for r in miss["missing"]], ["scripts/b.py"])


class PatchManifestAndDocsIndexTests(unittest.TestCase):
    def test_patch_manifest_digests_match_disk(self):
        manifest = json.loads((REPO / "patches/MANIFEST.json").read_text())
        self.assertEqual(manifest["schema"], 1)
        self.assertGreaterEqual(len(manifest["patches"]), 3)
        for entry in manifest["patches"]:
            path = REPO / entry["path"]
            self.assertTrue(path.is_file(), f"missing patch: {path}")
            actual = hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(actual, entry["sha256"], f"digest mismatch for {entry['name']}")

    def test_docs_index_links_exist(self):
        index_text = (REPO / "docs/INDEX.md").read_text()
        links = re.findall(r"\]\(([^)]+\.md)\)", index_text)
        self.assertGreaterEqual(len(links), 10)
        for link in links:
            self.assertTrue((REPO / "docs" / link).is_file(), f"broken docs/INDEX.md link: {link}")


if __name__ == "__main__":
    unittest.main()
