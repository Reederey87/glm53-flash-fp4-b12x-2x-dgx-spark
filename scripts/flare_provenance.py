"""Local export provenance; supplemental evidence, not signed core metadata."""
import hashlib
import json
from pathlib import Path

from flare_candidate import REFRESH_FLARE, image_slots, reviewed_stack, stack_directory

VISION_FLARE = REFRESH_FLARE
V075_FLARE = "a0df39ba0943e6fa75072600f3da433b0c1167f5"
VISION_PATCH = "patches/recipes-glm53-vision-a16.patch"
# The same vision patch, recorded per reviewed stack because its source digests are per revision.
VISION_PATCHES = {VISION_FLARE: VISION_PATCH, V075_FLARE: "patches/stack-075/recipes-glm53-vision-a16.patch"}
VISION_SOURCE = "hyperflare_recipes/recipes/glm53/vision.py"
# Reviewed upstream fixes for the v0.7.4 exporter: (patch path, patched source, pinned revision key),
# applied in order. Sources are relative to the overlay: hyperflare_recipes/..., flashinfer/... or ignition/...
EXPORT_FIXES = (
    ("patches/recipes-swiglu-down-benchmark-336.patch",
     "hyperflare_recipes/components/dense_epilogues.py", "hyperflare_recipes_revision"),
    ("patches/flashinfer-moe-preparation-437-397.patch",
     "flashinfer/experimental/b12x/moe/fused_moe/_preparation.py", "flashinfer_revision"),
    ("patches/flashinfer-preparation-session-437-397.patch",
     "flashinfer/experimental/b12x/preparation/session.py", "flashinfer_revision"),
    ("patches/flashinfer-preparation-types-397.patch",
     "flashinfer/experimental/b12x/preparation/types.py", "flashinfer_revision"),
    ("patches/flashinfer-compiler-external-fingerprint-356.patch",
     "flashinfer/experimental/b12x/_lib/compiler.py", "flashinfer_revision"),
    ("patches/flashinfer-source-dependencies-356.patch",
     "flashinfer/experimental/b12x/_lib/source_dependencies.py", "flashinfer_revision"),
    ("patches/flare-roce-load-programs-954.patch",
     "ignition/components/roce/_preparation.py", "flare_revision"),
)
# v0.7.5 has every v0.7.4 fix upstream except open Flare #954.
EXPORT_FIXES_BY_FLARE = {
    VISION_FLARE: EXPORT_FIXES,
    V075_FLARE: (("patches/stack-075/flare-roce-load-programs-954.patch",
                  "ignition/components/roce/_preparation.py", "flare_revision"),),
}
PIN_KEYS = ("hyperflare_recipes_revision", "flashinfer_revision", "flare_revision")
PIN_REPOS = {"hyperflare_recipes_revision": "hyperflare-recipes", "flashinfer_revision": "flashinfer",
             "flare_revision": "flare"}


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def export_fixes(recipe):
    """Upstream recipes, FlashInfer and Ignition fixes pinned to a reviewed exporter; applied to text and vision exports."""
    expected = EXPORT_FIXES_BY_FLARE.get(recipe.get('flare_revision'))
    if expected is None:
        return []
    from flare_refresh_stack import RELEASES, validate_recipe
    validate_recipe(recipe)
    root = Path(recipe['runtime_root'])
    catalog = json.loads((root / 'patches/MANIFEST.json').read_bytes())
    # Every export fix in the catalog must be a reviewed one, pinned to its own stack and listed once;
    # a catalog may omit whole stacks (production holds stack-074 only). This stack applies only its own.
    reviewed = {path: (source, key, RELEASES[flare]['revisions'][PIN_REPOS[key]])
                for flare, fixes in EXPORT_FIXES_BY_FLARE.items() for path, source, key in fixes}
    fixes = [p for p in catalog['patches'] if p.get('status') == 'export-fix']
    paths = [p.get('path') for p in fixes]

    def drift(p):
        source, key, pin = reviewed.get(p.get('path'), (None, None, None))
        return (key is None or p.get('source') != source or p.get(key) != pin
                or [k for k in PIN_KEYS if k in p] != [key])
    if catalog.get('schema') != 1 or len(set(paths)) != len(paths) or any(map(drift, fixes)):
        raise ValueError('export fixes in MANIFEST.json differ from the reviewed set')
    own = {path for path, _, _ in expected}
    entries = [p for p in fixes if p['path'] in own]
    if [(p['path'], p['source'], reviewed[p['path']][1]) for p in entries] != list(expected):
        raise ValueError('export fixes in MANIFEST.json differ from the reviewed set')
    for entry, (_, _, key) in zip(entries, expected):
        if entry[key] != recipe[key] or entry['sha256'] != sha256(root / entry['path']):
            raise ValueError('export fix pin or digest differs from MANIFEST.json')
    return entries


def vision_patch(recipe):
    """Bind the patch to the reviewed split exporter and verify its local bytes."""
    if not image_slots(recipe):
        return None
    path = VISION_PATCHES.get(recipe['flare_revision'])
    if path is None:
        raise ValueError('vision requires a reviewed exporter (v0.7.4 with #708, or v0.7.5)')
    from flare_refresh_stack import validate_recipe
    validate_recipe(recipe)
    root = Path(recipe['runtime_root'])
    catalog = json.loads((root / 'patches/MANIFEST.json').read_bytes())
    entries = [p for p in catalog['patches'] if p['path'] == path]
    if (catalog.get('schema') != 1 or len(entries) != 1
            or entries[0]['hyperflare_recipes_revision'] != recipe.get('hyperflare_recipes_revision')
            or entries[0]['sha256'] != sha256(root / path)):
        raise ValueError('vision patch pin or digest differs from MANIFEST.json')
    return entries[0]


def verify_export_argv(recipe, argv):
    if not isinstance(argv, list) or not all(isinstance(arg, str) for arg in argv):
        raise ValueError('invalid export argv')
    slots = image_slots(recipe)
    expected = ['--image-concurrency', str(slots)] if slots else ['--language-model-only']
    flags = {'--image-concurrency', '--language-model-only', '--no-language-model-only',
             '--native-dense-activations', '--no-native-dense-activations'}
    selected = []
    for i, arg in enumerate(argv):
        if arg.partition('=')[0] in flags:
            selected.append(arg)
            if arg == '--image-concurrency':
                selected.extend(argv[i+1:i+2])
    if recipe.get('native_dense_activations', False):
        expected.append('--native-dense-activations')
    if sorted(selected) != sorted(expected):
        raise ValueError('export argv differs from vision or activation options')


def verify_plan(recipe, plan):
    slots = image_slots(recipe)
    expected = {'repository': recipe['model'], 'revision': recipe['checkpoint_revision'],
                'tensor_parallel': 2, 'max_concurrency': recipe['concurrency'],
                'prefill_chunk': recipe['prefill_chunk'],
                'context_parallel': recipe.get('context_parallel', False),
                'language_model_only': not slots, 'image_concurrency': slots,
                'native_dense_activations': recipe.get('native_dense_activations', False)}
    for key in ('row_shard_prefill', 'row_shard_attention'):
        if key in recipe:
            expected[key] = recipe[key]
    for key, value in expected.items():
        if type(plan.get(key)) is not type(value) or plan[key] != value:
            raise ValueError(f'resolved plan {key} differs from recipe')
    speculation = plan.get('speculation') or {}
    if speculation.get('draft_tokens') != recipe['mtp_drafts'] or speculation.get('adaptive') is not False:
        raise ValueError('resolved speculation differs from recipe')


def export_receipt(recipe, command, log, previous_primaries, *, recipes_patch_sha256=None,
                   export_fixes_sha256=()):
    """Called only after successful export; bind its resolved plan to a new core."""
    plans, entries = [], []
    for line in Path(log).read_text().splitlines():
        if line.startswith('{"plan":'):
            plans.append(json.loads(line)['plan'])
        if line.startswith('Exported cache entry: '):
            entries.append(line.removeprefix('Exported cache entry: '))
    if len(plans) != 1 or len(entries) != 1:
        raise ValueError('export must report exactly one resolved plan and cache entry')
    native = recipe.get('native_dense_activations', False)
    if plans[0].get('native_dense_activations') is not native:
        raise ValueError('resolved native activation option differs from recipe')
    verify_plan(recipe, plans[0])
    verify_export_argv(recipe, command)
    patch = vision_patch(recipe)
    if recipes_patch_sha256 != (patch['sha256'] if patch else None):
        raise ValueError('applied recipes patch differs from recipe')
    fixes = [p['sha256'] for p in export_fixes(recipe)]
    if list(export_fixes_sha256) != fixes:
        raise ValueError('applied export fixes differ from MANIFEST.json')
    root = Path(recipe['runtime_root']).resolve()
    primary = (Path(entries[0]) / 'model.safetensors').resolve()
    if not primary.is_relative_to(root / 'cores') or primary in previous_primaries:
        raise ValueError('export must publish a new primary inside the candidate cache')
    receipt = {'schema': 1, 'evidence': 'successful local export; unsigned supplemental provenance',
               'core_primary': str(primary), 'core_primary_sha256': sha256(primary),
               'plan': plans[0], 'argv': command, 'log_sha256': sha256(log),
               'flare_revision': recipe['flare_revision'],
               'checkpoint_revision': recipe['checkpoint_revision']}
    if 'flashinfer_revision' in recipe:
        receipt['flashinfer_revision'] = recipe['flashinfer_revision']
    if 'hyperflare_recipes_revision' in recipe:
        receipt['hyperflare_recipes_revision'] = recipe['hyperflare_recipes_revision']
    if reviewed_stack(recipe):
        from flare_refresh_stack import release, verified_lock
        lock = stack_directory(recipe) / "hyperflare-recipes/uv.lock"
        digest = release(recipe['flare_revision'])['lock_sha256']
        receipt['export_lock_sha256'] = hashlib.sha256(verified_lock(lock, digest)).hexdigest()
    if patch:
        receipt['recipes_patch_sha256'] = recipes_patch_sha256
    if fixes:
        receipt['export_fixes_sha256'] = fixes
    return receipt


def verify_export_receipt(recipe, state):
    """Require separately accepted provenance for the requested activation arm."""
    root = Path(recipe['runtime_root']).resolve()
    path = Path(state.get('export_receipt', '')).resolve()
    if not path.is_relative_to(root / 'local'):
        raise ValueError('accepted export provenance is missing or outside candidate local directory')
    if sha256(path) != state.get('export_receipt_sha256'):
        raise ValueError('export provenance changed after acceptance')
    receipt = json.loads(path.read_text())
    if receipt.get('schema') != 1:
        raise ValueError('unsupported export provenance schema')
    for key in ('core_primary', 'core_primary_sha256'):
        if receipt.get(key) != state[key]:
            raise ValueError('export provenance belongs to a different core')
    for key in ('flare_revision', 'checkpoint_revision'):
        if receipt.get(key) != recipe[key]:
            raise ValueError('export provenance source pin differs from recipe')
    if 'hyperflare_recipes_revision' in recipe:
        if receipt.get('hyperflare_recipes_revision') != recipe['hyperflare_recipes_revision']:
            raise ValueError('export provenance hyperflare_recipes pin differs from recipe')
        if receipt.get('flashinfer_revision') != recipe['flashinfer_revision']:
            raise ValueError('export provenance flashinfer pin differs from recipe')
    if reviewed_stack(recipe):
        from flare_refresh_stack import release, verified_lock
        lock = stack_directory(recipe) / "hyperflare-recipes/uv.lock"
        digest = release(recipe['flare_revision'])['lock_sha256']
        if receipt.get('export_lock_sha256') != hashlib.sha256(verified_lock(lock, digest)).hexdigest():
            raise ValueError('export provenance dependency lock mismatch')
    native = recipe.get('native_dense_activations', False)
    if receipt.get('plan', {}).get('native_dense_activations') is not native:
        raise ValueError('accepted core activation option differs from recipe')
    verify_plan(recipe, receipt['plan'])
    verify_export_argv(recipe, receipt.get('argv'))
    patch = vision_patch(recipe)
    if (('recipes_patch_sha256' in receipt) != bool(patch)
            or patch and receipt['recipes_patch_sha256'] != patch['sha256']):
        raise ValueError('accepted recipes patch differs from recipe')
    fixes = [p['sha256'] for p in export_fixes(recipe)]
    if (('export_fixes_sha256' in receipt) != bool(fixes)
            or fixes and receipt['export_fixes_sha256'] != fixes):
        raise ValueError('accepted export fixes differ from recipe')
