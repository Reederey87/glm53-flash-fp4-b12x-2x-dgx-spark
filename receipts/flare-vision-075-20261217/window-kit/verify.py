import sys,json,hashlib,subprocess
from pathlib import Path
sys.path.insert(0,'scripts')
import flare_run as f
rank,arm,cap=sys.argv[1:]
recipe=f.serving_recipe(f.load_recipe(f.RECIPE))
assert recipe['native_arm']==arm and recipe.get('scheduler_mixed_prefill_max_tokens')==(None if cap=='off' else int(cap))
root=Path(recipe['runtime_root'])
state=json.loads((root/'local/accepted-core.json').read_bytes())
assert state['core_id'].startswith('61367345')
expected=f.serving_command(recipe,int(rank),state)
pid=subprocess.check_output(['pgrep','-u','nvidia','-x','flare'],text=True).strip()
assert pid.isdigit()
proc=Path('/proc')/pid
argv=(proc/'cmdline').read_bytes().rstrip(b'\x00').decode().split('\x00')
assert argv==expected
assert (proc/'exe').resolve()==Path(expected[0])
manifest=json.loads((root/'native'/arm/'manifest.json').read_bytes())
assert arm.startswith('f754cd21') and cap=='512'
assert manifest['binary_sha256'].startswith('9589d250')
visible={}
for flag,value in {'--rank': rank,'--max-concurrency':'4','--mtp-draft-tokens':'3','--memory-limit':'-4G','--scheduler-policy':'balanced','--prefix-cache-memory':'0','--lossless-kv-compression':'cpu','--prefix-cache-disk-limit':'200G','--prefix-cache-max-age':'168h'}.items():
    assert argv[argv.index(flag)+1]==value,flag
    visible[flag]=value
assert '--no-mtp-adaptive-verification' in argv and '--verify-weights' in argv
print(json.dumps(dict(rank=int(rank),manifest=arm,sha256=manifest['binary_sha256'],core=state['core_id'],cap=cap,controls=visible)))
