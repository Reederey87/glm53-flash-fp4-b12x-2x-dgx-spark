import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import signal
import subprocess

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import flare_run
from flare_candidate import RECIPE, load_recipe
from flare_run import serving_command, serving_recipe
from flare_provenance import export_receipt


class RuntimeContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.recipe = load_recipe(RECIPE)
        self.recipe['runtime_root'] = str(self.root)
        (self.root/'cores').mkdir()
        self.core = self.root/'cores/model.safetensors'
        self.core.write_bytes(b'fixture primary')
        self.key = bytes(range(32))
        self.profile = self.root/'development-publisher.json'
        self.profile.write_text(json.dumps([{'namespace': 'local-development', 'public_key': list(self.key)}]))
        self.state = {'publisher_profile_sha256': hashlib.sha256(self.profile.read_bytes()).hexdigest(),
                      'key_fingerprint': hashlib.sha256(self.key).hexdigest(),
                      'core_primary': str(self.core),
                      'core_primary_sha256': hashlib.sha256(self.core.read_bytes()).hexdigest()}
        (self.root/'local').mkdir()
        self.receipt = self.root/'local/export.json'
        self.plan = {'native_dense_activations': True, 'repository': self.recipe['model'],
            'revision': self.recipe['checkpoint_revision'], 'tensor_parallel': 2,
            'max_concurrency': 4, 'prefill_chunk': 4096, 'context_parallel': self.recipe['context_parallel'],
            'row_shard_prefill': self.recipe.get('row_shard_prefill', False),
            'row_shard_attention': self.recipe.get('row_shard_attention', False),
            'language_model_only': True, 'image_concurrency': 0,
            'speculation': {'draft_tokens': 3, 'adaptive': False}}
        receipt_data = {'schema': 1, 'core_primary': str(self.core),
            'core_primary_sha256': self.state['core_primary_sha256'],
            'plan': self.plan, 'argv': ['--language-model-only', '--native-dense-activations'],
            'flare_revision': self.recipe['flare_revision'],
            'checkpoint_revision': self.recipe['checkpoint_revision']}
        for key in ('hyperflare_recipes_revision', 'flashinfer_revision'):
            if key in self.recipe:
                receipt_data[key] = self.recipe[key]
        self.receipt.write_text(json.dumps(receipt_data))
        self.state.update(export_receipt=str(self.receipt),
                          export_receipt_sha256=hashlib.sha256(self.receipt.read_bytes()).hexdigest())

    def test_old_or_mismatched_export_rejected(self):
        old = {k:v for k,v in self.state.items() if not k.startswith('export_receipt')}
        with self.assertRaisesRegex(ValueError, 'provenance is missing'):
            serving_command(self.recipe, 0, old)
        with self.assertRaisesRegex(ValueError, 'activation option differs'):
            serving_command(dict(self.recipe, native_dense_activations=False), 1, self.state)
        data = json.loads(self.receipt.read_text())
        data['core_primary_sha256'] = '0'*64
        self.receipt.write_text(json.dumps(data))
        self.state['export_receipt_sha256'] = hashlib.sha256(self.receipt.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError, 'different core'):
            serving_command(self.recipe, 0, self.state)

    def test_export_requires_resolved_plan_and_new_primary(self):
        log = self.root/'export.log'
        log.write_text(json.dumps({'plan': self.plan})+'\n'
                       +'Exported cache entry: '+str(self.core.parent)+'\n')
        command = ['ignition', 'export', '--language-model-only', '--native-dense-activations']
        receipt = export_receipt(self.recipe, command, log, set())
        self.assertEqual(receipt['core_primary_sha256'], self.state['core_primary_sha256'])
        with self.assertRaisesRegex(ValueError, 'new primary'):
            export_receipt(self.recipe, command, log, {self.core})
        with self.assertRaisesRegex(ValueError, 'argv differs'):
            export_receipt(self.recipe, ['ignition', 'export'], log, set())
        log.write_text('Exported cache entry: '+str(self.core.parent)+'\n')
        with self.assertRaisesRegex(ValueError, 'exactly one resolved plan'):
            export_receipt(self.recipe, command, log, set())

    def test_native_flag_on_export_only_and_strict_boolean(self):
        from flare_candidate import render
        self.assertIn('--native-dense-activations', render(self.recipe, 0)['prepare'])
        self.assertNotIn('--native-dense-activations', render(self.recipe, 1)['prepare'])
        self.assertNotIn('--native-dense-activations', render(self.recipe, 0)['serve'])
        self.assertNotIn('--native-dense-activations', render(dict(self.recipe, native_dense_activations=False), 0)['prepare'])
        for value in ('true', 1, None):
            with self.assertRaisesRegex(ValueError, 'must be a boolean'):
                render(dict(self.recipe, native_dense_activations=value), 0)

    def test_exact_acceptance_and_isolated_endpoint(self):
        cmd = serving_command(self.recipe, 0, self.state)
        self.assertEqual(cmd[cmd.index('--dangerously-approve-key')+1], self.state['key_fingerprint'])
        self.assertEqual(cmd[cmd.index('--dangerously-accept-publisher')+1], 'local-development')
        self.assertIn('127.0.0.1', cmd)
        self.assertIn('8001', cmd)
        self.assertIn('--verify-weights', cmd)
        self.assertNotIn(str(self.core), serving_command(self.recipe, 1, self.state))

    def test_changed_profile_or_primary_rejected(self):
        self.core.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'primary changed'):
            serving_command(self.recipe, 0, self.state)
        self.profile.write_text('[]')
        with self.assertRaisesRegex(ValueError, 'profile changed'):
            serving_command(self.recipe, 1, self.state)

    def test_core_escape_rejected(self):
        self.state['core_primary'] = str(self.root/'outside.safetensors')
        with self.assertRaisesRegex(ValueError, 'isolated candidate'):
            serving_command(self.recipe, 0, self.state)

    def test_fingerprint_rejected(self):
        self.state['key_fingerprint'] = '0'*64
        with self.assertRaisesRegex(ValueError, 'fingerprint mismatch'):
            serving_command(self.recipe, 1, self.state)

    def test_last_reserve_arm_changes_serving_only(self):
        from flare_candidate import render
        original = render(self.recipe, 0)
        self.assertEqual(serving_recipe(self.recipe), self.recipe)
        (self.root/'.env').write_text('# trial ledger\nFLARE_SERVE_RESERVE_GIB=4\nUNRELATED=ignored\nFLARE_SERVE_RESERVE_GIB=3\n')
        candidate = serving_recipe(self.recipe)
        rendered = render(candidate, 0)
        self.assertEqual(rendered['config_toml'], original['config_toml'])
        self.assertEqual(rendered['prepare'], original['prepare'])
        self.assertEqual(rendered['serve'][rendered['serve'].index('--memory-limit')+1], '-3G')
        self.assertNotIn('serve_reserve_gib', self.recipe)
        with (self.root/'.env').open('a') as f:
            f.write('FLARE_SERVE_RESERVE_GIB=4\n')
        reverted = render(serving_recipe(self.recipe), 0)
        self.assertEqual(reverted['serve'], original['serve'])

    def test_invalid_reserve_arm_is_not_evaluated(self):
        for value in ('0', '-3', '3; false', '$(false)', '0.875', 'NaN', 'inf', '3e0', '３'):
            (self.root/'.env').write_text('FLARE_SERVE_RESERVE_GIB='+value+'\n')
            with self.assertRaisesRegex(ValueError, 'finite decimal'):
                serving_recipe(self.recipe)

    def test_fractional_reserve_reaches_both_ranks_without_export_change(self):
        from flare_candidate import render, serving_reserve_gib
        original = render(self.recipe, 0)
        (self.root/'.env').write_text('FLARE_SERVE_RESERVE_GIB=4\nFLARE_SERVE_RESERVE_GIB=3.875\n')
        candidate = serving_recipe(self.recipe)
        for rank in (0, 1):
            argv = render(candidate, rank)['serve']
            self.assertEqual(argv[argv.index('--memory-limit') + 1], '-3.875G')
        self.assertEqual(render(candidate, 0)['prepare'], original['prepare'])
        self.assertEqual(render(candidate, 0)['config_toml'], original['config_toml'])
        with (self.root/'.env').open('a') as f:
            f.write('FLARE_SERVE_RESERVE_GIB=4.0\n')
        self.assertEqual(render(serving_recipe(self.recipe), 0)['serve'], original['serve'])
        for invalid in (True, float('nan'), float('inf'), -1, .875):
            with self.assertRaises(ValueError):
                serving_reserve_gib(invalid)

    def test_effective_assignment_can_correct_an_invalid_historical_arm(self):
        (self.root/'.env').write_text('FLARE_SERVE_RESERVE_GIB=$(false)\n'
            'FLARE_SCHEDULER_POLICY=invalid\nFLARE_NATIVE_ARM=invalid\n'
            'FLARE_SCHEDULER_TRACE=BAD.jsonl\nFLARE_SERVE_RESERVE_GIB=4\n'
            'FLARE_SCHEDULER_POLICY=balanced\nFLARE_NATIVE_ARM=upstream\n'
            'FLARE_SCHEDULER_TRACE=off\n')
        recipe = serving_recipe(self.recipe)
        self.assertEqual([recipe[k] for k in ('serve_reserve_gib','scheduler_policy','native_arm','scheduler_trace')],
                         [4,'balanced','upstream','off'])
        with (self.root/'.env').open('a') as file:
            file.write('FLARE_SCHEDULER_TRACE=BAD.jsonl\n')
        with self.assertRaisesRegex(ValueError,'local JSONL filename'):
            serving_recipe(self.recipe)

    def native_arm(self, trace=False):
        patch = self.root/'qualification/flare-prefill-latency.patch'
        patch.parent.mkdir()
        patch.write_bytes(b'host policy fixture')
        locks = {}
        for name in ('helios/Cargo.lock', 'flare-cli/Cargo.lock'):
            path = self.root/'upstream/flare'/name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(name.encode())
            locks[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        manifest = {'schema': 1, 'kind': 'prefill-latency',
            'flare_revision': self.recipe['flare_revision'],
            'patch_sha256': hashlib.sha256(patch.read_bytes()).hexdigest(),
            'binary_sha256': hashlib.sha256(b'native executable fixture').hexdigest(),
            'lock_sha256': locks}
        if trace:
            capture = patch.with_name('flare-scheduler-trace.patch')
            capture.write_bytes(b'trace fixture')
            manifest.update(trace_patch_sha256=hashlib.sha256(capture.read_bytes()).hexdigest(), trace_schema=1)
        data = json.dumps(manifest).encode()
        arm = hashlib.sha256(data).hexdigest()
        directory = self.root/'native'/arm
        directory.mkdir(parents=True)
        (directory/'manifest.json').write_bytes(data)
        (directory/'flare').write_bytes(b'native executable fixture')
        (self.root/'.env').write_text(f'FLARE_NATIVE_ARM={arm}\nFLARE_SCHEDULER_POLICY=latency\n')
        return directory

    def test_trace_is_explicit_head_only_and_cannot_overwrite(self):
        self.native_arm(trace=True)
        with (self.root/'.env').open('a') as f:
            f.write('FLARE_SCHEDULER_TRACE=probe.jsonl\n')
        recipe = serving_recipe(self.recipe)
        head = serving_command(recipe, 0, self.state)
        self.assertEqual(head[head.index('--scheduler-trace')+1], str(self.root/'local/probe.jsonl'))
        self.assertNotIn('--scheduler-trace', serving_command(recipe, 1, self.state))
        (self.root/'local/probe.jsonl').write_text('retained evidence')
        with self.assertRaisesRegex(ValueError, 'must not exist'):
            serving_command(recipe, 0, self.state)
        with (self.root/'.env').open('a') as f:
            f.write('FLARE_SCHEDULER_TRACE=off\n')
        self.assertNotIn('--scheduler-trace', serving_command(serving_recipe(self.recipe), 0, self.state))

    def test_trace_requires_verified_contract_and_rejects_path_escape(self):
        self.native_arm()
        with self.assertRaisesRegex(ValueError, 'lacks the qualified trace contract'):
            serving_command(dict(serving_recipe(self.recipe), scheduler_trace='probe.jsonl'), 0, self.state)
        for value in ('../escape.jsonl', '/tmp/probe.jsonl', '$(false).jsonl'):
            (self.root/'.env').write_text('FLARE_SCHEDULER_TRACE='+value+'\n')
            with self.assertRaisesRegex(ValueError, 'local JSONL filename'):
                serving_recipe(self.recipe)

    def test_trace_patch_mutation_rejected_even_with_capture_off(self):
        self.native_arm(trace=True)
        (self.root/'qualification/flare-scheduler-trace.patch').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'trace patch digest mismatch'):
            serving_command(serving_recipe(self.recipe), 1, self.state)

    def test_native_policy_arm_preserves_core_export_and_has_explicit_rollback(self):
        from flare_candidate import render
        original = render(self.recipe, 0)
        directory = self.native_arm()
        recipe = serving_recipe(self.recipe)
        for rank in (0, 1):
            cmd = serving_command(recipe, rank, self.state)
            self.assertEqual(cmd[0], str(directory/'flare'))
            self.assertEqual(cmd[cmd.index('--scheduler-policy')+1], 'latency')
            self.assertIn('--verify-weights', cmd)
        updated = render(recipe, 0)
        self.assertEqual(updated['prepare'], original['prepare'])
        self.assertEqual(updated['config_toml'], original['config_toml'])
        with (self.root/'.env').open('a') as f:
            f.write('FLARE_NATIVE_ARM=upstream\nFLARE_SCHEDULER_POLICY=balanced\n')
        reverted = serving_command(serving_recipe(self.recipe), 0, self.state)
        self.assertEqual(reverted[0], original['serve'][0])
        self.assertEqual(reverted[reverted.index('--scheduler-policy')+1], 'balanced')

    def test_native_arm_rejects_mutated_artifacts_and_symlinks(self):
        directory = self.native_arm()
        recipe = serving_recipe(self.recipe)
        for path in (directory/'manifest.json', directory/'flare',
                     self.root/'qualification/flare-prefill-latency.patch',
                     self.root/'upstream/flare/helios/Cargo.lock'):
            original = path.read_bytes()
            path.write_bytes(original + b'changed')
            with self.assertRaisesRegex(ValueError, 'mismatch'):
                serving_command(recipe, 0, self.state)
            path.write_bytes(original)
        binary = directory/'flare'
        outside = self.root/'outside-binary'
        binary.rename(outside)
        binary.symlink_to(outside)
        with self.assertRaisesRegex(ValueError, 'immutable directory'):
            serving_command(recipe, 1, self.state)

    def test_invalid_native_arm_and_policy_are_rejected_without_evaluation(self):
        from flare_candidate import render
        for line in ('FLARE_NATIVE_ARM=../../b12x', 'FLARE_NATIVE_ARM=$(false)',
                     'FLARE_NATIVE_ARM='+'A'*64, 'FLARE_SCHEDULER_POLICY=latency; false'):
            (self.root/'.env').write_text(line+'\n')
            with self.assertRaises(ValueError):
                serving_recipe(self.recipe)
        with self.assertRaisesRegex(ValueError, 'verified native arm'):
            render(dict(self.recipe, scheduler_policy='latency'), 0)

    def test_upstream_binary_refresh_arm_verified_and_rejects_latency_or_tamper(self):
        binary_bytes = b'#!/bin/sh\necho fake-upstream-flare\n'
        manifest = {
            'schema': 1,
            'kind': 'upstream-binary-refresh',
            'flare_binary_revision': '571a44712a281dd2b523585ad57a8811405d063d',
            'binary_sha256': hashlib.sha256(binary_bytes).hexdigest(),
            'lock_sha256': {
                'helios/Cargo.lock': 'a' * 64,
                'flare-cli/Cargo.lock': 'b' * 64,
            },
        }
        data = (json.dumps(manifest, indent=2, sort_keys=True) + '\n').encode()
        arm = hashlib.sha256(data).hexdigest()
        dest = self.root / 'native' / arm
        dest.mkdir(parents=True)
        (dest / 'manifest.json').write_bytes(data)
        (dest / 'flare').write_bytes(binary_bytes)
        (self.root / '.env').write_text(f'FLARE_NATIVE_ARM={arm}\nFLARE_SCHEDULER_POLICY=balanced\nFLARE_SCHEDULER_TRACE=off\n')
        recipe = serving_recipe(self.recipe)
        cmd = serving_command(recipe, 0, self.state)
        self.assertEqual(cmd[0], str(dest / 'flare'))
        self.assertIn('balanced', cmd)

        # Reject custom latency policy on pure upstream refresh binary.
        (self.root / '.env').write_text(f'FLARE_NATIVE_ARM={arm}\nFLARE_SCHEDULER_POLICY=latency\n')
        with self.assertRaisesRegex(ValueError, 'custom latency policy'):
            serving_command(serving_recipe(self.recipe), 0, self.state)

        # Reject binary tampering.
        (self.root / '.env').write_text(f'FLARE_NATIVE_ARM={arm}\nFLARE_SCHEDULER_POLICY=balanced\n')
        (dest / 'flare').write_bytes(b'tampered')
        with self.assertRaisesRegex(ValueError, 'binary digest mismatch'):
            serving_command(serving_recipe(self.recipe), 0, self.state)

    def test_refresh_patch_requires_its_exact_binary_revision(self):
        revision = flare_run.VISION_FLARE
        payload = b"test"
        digest = hashlib.sha256(payload).hexdigest()
        patch_path = "patches/example.patch"
        (self.root / "patches").mkdir(exist_ok=True)
        (self.root / patch_path).write_bytes(payload)
        manifest = dict(schema=1, kind="upstream-binary-refresh", binary_sha256=digest,
                        flare_binary_revision=revision, patch_path=patch_path, patch_sha256=digest,
                        lock_sha256={"helios/Cargo.lock": digest, "flare-cli/Cargo.lock": digest})
        raw = json.dumps(manifest).encode()
        arm = hashlib.sha256(raw).hexdigest()
        dest = self.root / "native" / arm
        dest.mkdir(parents=True)
        (dest / "manifest.json").write_bytes(raw)
        (dest / "flare").write_bytes(payload)
        recipe = dict(self.recipe, native_arm=arm)
        entry = dict(path=patch_path, sha256=digest)
        for rev in (None, "f" * 40, revision):
            if rev:
                entry["flare_binary_revision"] = rev
            (self.root / "patches/MANIFEST.json").write_text(json.dumps(dict(schema=1, patches=[entry])))
            if rev != revision:
                with self.assertRaisesRegex(ValueError, "MANIFEST"):
                    flare_run.verify_native_arm(recipe, [str(dest / "flare")])
            else:
                flare_run.verify_native_arm(recipe, [str(dest / "flare")])

    def test_prefix_cache_disk_and_cpu_compression_flags_and_rollback(self):
        from flare_candidate import render
        baseline_recipe = serving_recipe(self.recipe)
        disk_dir = str(self.root / 'prefix-cache')
        (self.root / '.env').write_text(
            f'FLARE_PREFIX_CACHE_DISK={disk_dir}\n'
            'FLARE_PREFIX_CACHE_DISK_LIMIT=200G\n'
            'FLARE_PREFIX_CACHE_MEMORY=0\n'
            'FLARE_PREFIX_CACHE_MAX_AGE=168h\n'
            'FLARE_LOSSLESS_KV_COMPRESSION=cpu\n'
        )
        enabled = serving_recipe(self.recipe)
        for rank in (0, 1):
            cmd = render(enabled, rank, str(self.core))['serve']
            self.assertIn('--prefix-cache-disk', cmd)
            self.assertEqual(cmd[cmd.index('--prefix-cache-disk') + 1], disk_dir)
            self.assertEqual(cmd[cmd.index('--prefix-cache-disk-limit') + 1], '200G')
            self.assertEqual(cmd[cmd.index('--prefix-cache-memory') + 1], '0')
            self.assertEqual(cmd[cmd.index('--prefix-cache-max-age') + 1], '168h')
            self.assertEqual(cmd[cmd.index('--lossless-kv-compression') + 1], 'cpu')

        # Append-only rollback to off restores exact baseline recipe.
        with (self.root / '.env').open('a') as handle:
            handle.write('FLARE_PREFIX_CACHE_DISK=off\nFLARE_LOSSLESS_KV_COMPRESSION=off\n')
        rolled_back = serving_recipe(self.recipe)
        self.assertEqual(rolled_back, baseline_recipe)

        # Reject non-zero memory on multi-host and compression without disk.
        (self.root / '.env').write_text(f'FLARE_PREFIX_CACHE_DISK={disk_dir}\nFLARE_PREFIX_CACHE_MEMORY=16G\n')
        with self.assertRaisesRegex(ValueError, 'must be 0'):
            serving_recipe(self.recipe)
        (self.root / '.env').write_text('FLARE_LOSSLESS_KV_COMPRESSION=cpu\n')
        with self.assertRaisesRegex(ValueError, 'requires prefix_cache_disk'):
            render(serving_recipe(self.recipe), 0, str(self.core))

        # Preflight disk headroom check enforces >= 2x limit.
        from collections import namedtuple
        Usage = namedtuple('Usage', ['total', 'used', 'free'])
        flare_run.check_prefix_cache_disk_headroom(
            enabled, disk_usage_fn=lambda _: Usage(1000 << 30, 500 << 30, 500 << 30))
        with self.assertRaisesRegex(RuntimeError, 'headroom too low'):
            flare_run.check_prefix_cache_disk_headroom(
                enabled, disk_usage_fn=lambda _: Usage(1000 << 30, 700 << 30, 300 << 30))

    def test_hyperflare_recipes_and_cp_and_row_shard_rendering(self):
        from flare_candidate import render
        s5_path = Path(__file__).resolve().parents[1] / 'recipes/flare-glm53-s5.json'
        s5 = load_recipe(s5_path)
        self.assertEqual(len(s5['hyperflare_recipes_revision']), 40)
        rendered = render(s5, 0)
        self.assertTrue(rendered['cwd'].endswith('upstream/hyperflare-recipes'))
        self.assertEqual(rendered['prepare_env'], {'B12X_W4A16_A4_PREFILL': '1'})
        self.assertEqual(render(s5, 1)['prepare_env'], {'B12X_W4A16_A4_PREFILL': '1'})
        self.assertIn('--no-context-parallel', rendered['prepare'])
        self.assertIn('--native-dense-activations', rendered['prepare'])
        self.assertNotIn('--row-shard-prefill', rendered['prepare'])

        cp = dict(s5, context_parallel=True, row_shard_prefill=True, row_shard_attention=True)
        cp_cmd = render(cp, 0)['prepare']
        self.assertNotIn('--no-context-parallel', cp_cmd)
        self.assertIn('--row-shard-prefill', cp_cmd)
        self.assertIn('--row-shard-attention', cp_cmd)

        with self.assertRaisesRegex(ValueError, 'requires row_shard_prefill'):
            render(dict(s5, row_shard_attention=True), 0)


class ShutdownTests(unittest.TestCase):
    def test_clean_head_allows_peer_to_exit_before_stop(self):
        commands = []
        states = iter(('active', 'active', 'inactive'))
        def run(command, **kwargs):
            commands.append(command)
            return subprocess.CompletedProcess(command, 0,
                next(states) if 'show' in command else '', '')
        with patch.object(subprocess, 'run', side_effect=run), patch.object(flare_run.time, 'sleep'):
            flare_run.stop_peer(['ssh', 'peer'], 'worker.service', True)
        self.assertEqual([c[4] for c in commands], ['show', 'show', 'show', 'stop'])

    def test_peer_drain_is_bounded_and_failed_head_skips_it(self):
        clock = [0.0]
        def sleep(seconds):
            clock[0] += seconds
        def run(command, **kwargs):
            return subprocess.CompletedProcess(command, 0, 'active', '')
        with patch.object(subprocess, 'run', side_effect=run) as process, \
             patch.object(flare_run.time, 'monotonic', side_effect=lambda: clock[0]), \
             patch.object(flare_run.time, 'sleep', side_effect=sleep):
            flare_run.stop_peer(['ssh', 'peer'], 'worker.service', True)
            self.assertEqual(clock[0], 30)
            self.assertIn('stop', process.call_args.args[0])
            process.reset_mock()
            flare_run.stop_peer(['ssh', 'peer'], 'worker.service', False)
            process.assert_called_once()
            self.assertIn('stop', process.call_args.args[0])

    def run_peer_failure(self, *, shutdown=False, timeout=False, native_code=0):
        handlers = {}
        recipe = load_recipe(RECIPE)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        recipe['runtime_root'] = temp.name
        (Path(temp.name)/'local').mkdir()
        child = Mock(returncode=None, pid=123)
        child.poll.side_effect = lambda: child.returncode
        child.terminate.side_effect = lambda: setattr(child, 'returncode', native_code)

        def run(command, **kwargs):
            if '--property=ActiveState' in command:
                if shutdown:
                    handlers[signal.SIGTERM](signal.SIGTERM, None)
                if timeout:
                    raise subprocess.TimeoutExpired(command, 20)
                return subprocess.CompletedProcess(command, 255, '', 'connection closed')
            return subprocess.CompletedProcess(command, 0, '', '')

        with patch.object(sys, 'argv', ['flare_run.py', 'serve', '0']), \
             patch.object(flare_run, 'load_recipe', return_value=recipe), \
             patch.object(flare_run, 'inspect_host', return_value={}), \
             patch.object(flare_run, 'blockers', return_value=[]), \
             patch.object(flare_run, 'serving_command', return_value=['fake-native-server']), \
             patch.object(Path, 'read_text', return_value='{}'), \
             patch.object(subprocess, 'check_output', return_value=''), \
             patch.object(subprocess, 'run', side_effect=run), \
             patch.object(subprocess, 'Popen', return_value=child), \
             patch.object(signal, 'signal', side_effect=lambda signum, fn: handlers.update({signum: fn})):
            return flare_run.main()

    def test_sigterm_during_peer_check_is_clean_shutdown(self):
        self.assertEqual(self.run_peer_failure(shutdown=True), 0)
        self.assertEqual(self.run_peer_failure(shutdown=True, timeout=True), 0)

    def test_shutdown_does_not_mask_native_failure(self):
        self.assertEqual(self.run_peer_failure(shutdown=True, native_code=7), 7)
        self.assertEqual(self.run_peer_failure(shutdown=True, native_code=-signal.SIGTERM), 143)

    def test_forced_kill_retains_native_result(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root/'local').mkdir()
            child = Mock(returncode=None, pid=456)
            child.poll.return_value = None
            def wait(**kwargs):
                if kwargs:
                    raise subprocess.TimeoutExpired('native', 60)
                child.returncode = -signal.SIGKILL
                return child.returncode
            child.wait.side_effect = wait
            code = flare_run.finish_child(child, root, 'serve', 1, 'a'*32, True)
            result = json.loads(next((root/'local').glob('*.json')).read_text())
            self.assertEqual(code, 137)
            self.assertEqual(result['native_returncode'], -9)
            self.assertTrue(result['forced_kill'])
            self.assertTrue(result['shutdown_requested'])
            self.assertEqual(result['invocation_id'], 'a'*32)
            child.kill.assert_called_once()

    def test_unexpected_peer_failure_remains_fatal(self):
        with self.assertRaisesRegex(RuntimeError, 'peer failed'):
            self.run_peer_failure()
        with self.assertRaises(subprocess.TimeoutExpired):
            self.run_peer_failure(timeout=True)


if __name__ == '__main__':
    unittest.main()
