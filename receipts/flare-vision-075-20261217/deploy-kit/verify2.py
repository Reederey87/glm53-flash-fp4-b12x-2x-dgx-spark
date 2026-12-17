"""Usage: verify2.py RANK. The live native argv, executable and core are V's: arm, cap 512, vision core, image enabled."""
import sys, json, subprocess
from pathlib import Path
sys.path.insert(0, 'scripts')
import flare_run as f
rank = sys.argv[1]
d = Path('local/vision-075-20261217')
arm = json.loads((d / 'capped/artifact.json').read_bytes())['arm']
recipe = f.serving_recipe(f.load_recipe(f.RECIPE))
assert recipe['native_arm'] == arm and recipe.get('scheduler_mixed_prefill_max_tokens') == 512
assert recipe.get('vision') is True and recipe.get('image_concurrency') == 1
root = Path(recipe['runtime_root'])
raw = (root / 'local/accepted-core.json').read_bytes()
assert raw == (d / 'vision/accepted-core.json').read_bytes()
state = json.loads(raw)
expected = f.serving_command(recipe, int(rank), state)
pid = subprocess.check_output(['pgrep', '-u', 'nvidia', '-x', 'flare'], text=True).strip()
assert pid.isdigit()
proc = Path('/proc') / pid
argv = (proc / 'cmdline').read_bytes().rstrip(b'\x00').decode().split('\x00')
assert argv == expected
assert (proc / 'exe').resolve() == Path(expected[0])
manifest = json.loads((root / 'native' / arm / 'manifest.json').read_bytes())
assert manifest['flare_binary_revision'] == 'a0df39ba0943e6fa75072600f3da433b0c1167f5'
assert manifest['patch_sha256'] == '0714e51279fad1b7e18ab31789039975ea16e540000a316a547902203ad87029'
visible = {}
for flag, value in {'--rank': rank, '--max-concurrency': '4', '--mtp-draft-tokens': '3', '--memory-limit': '-4G',
                    '--scheduler-policy': 'balanced', '--scheduler-mixed-prefill-max-tokens': '512',
                    '--prefix-cache-memory': '0', '--lossless-kv-compression': 'cpu',
                    '--prefix-cache-disk-limit': '200G', '--prefix-cache-max-age': '168h'}.items():
    assert argv[argv.index(flag) + 1] == value, flag
    visible[flag] = value
assert '--no-mtp-adaptive-verification' in argv and '--verify-weights' in argv
print(json.dumps(dict(rank=int(rank), manifest=arm, sha256=manifest['binary_sha256'], core=state['core_id'], controls=visible)))
