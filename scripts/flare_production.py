"""Read-only production pin validation and bounded two-rank readiness."""
import argparse
import hashlib
import json
import math
import os
import re
from pathlib import Path
import socket
import subprocess
import time
import traceback
import urllib.request

from flare_alerts import capacity_condition
from flare_candidate import RECIPE, load_recipe
from flare_run import flare_healthy, serving_command, serving_recipe

ROOT = Path('/home/nvidia/b12x-flare')


class CapacityShortfall(ValueError):
    def __init__(self, tokens, minimum):
        self.tokens, self.minimum = tokens, minimum
        super().__init__(f'production cache capacity {tokens} is below the {minimum}-token gate')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fingerprints(recipe, core_bytes):
    # Existing approved text pins predate the explicit default.
    if recipe.get('vision') is False:
        recipe = {k: v for k, v in recipe.items() if k != 'vision'}
    return {'recipe_sha256': digest(json.dumps(recipe, sort_keys=True,
                                              separators=(',', ':')).encode()),
            'core_state_sha256': digest(core_bytes),
            'native_arm': recipe.get('native_arm', 'upstream')}


def validate_pin(pin, decision_bytes, actual, rank, *, root=ROOT):
    decision = json.loads(decision_bytes)
    if (pin.get('schema') != 1 or pin.get('decision_sha256') != digest(decision_bytes) or
            pin.get('ranks', {}).get(str(rank)) != actual or
            decision.get('native_arm') != actual['native_arm']):
        raise ValueError('production pin or qualification decision does not match runtime')
    capacity_floor(decision)
    arm = actual['native_arm']
    if arm != 'upstream':
        if not re.fullmatch('[0-9a-f]{64}', arm):
            raise ValueError('invalid production native arm')
        manifest = json.loads((root / 'native' / arm / 'manifest.json').read_bytes())
        if manifest.get('kind') == 'upstream-binary-refresh' or 'flare_binary_revision' in decision:
            revision = decision.get('flare_binary_revision')
            if (not isinstance(revision, str) or not re.fullmatch('[0-9a-f]{40}', revision)
                    or revision != manifest.get('flare_binary_revision')):
                raise ValueError('production binary revision differs from decision')
    return decision


def release_serves_images(decision, recipe):
    """The approved decision, not the installed recipe, says whether images are served.

    A text recipe installed by mistake must not switch the image check off, so a
    decision that names image_concurrency requires a matching vision recipe.
    """
    slots = decision.get('image_concurrency')
    if slots is None:
        return False
    if (type(slots) is not int or recipe.get('vision') is not True
            or recipe.get('image_concurrency') != slots):
        raise ValueError('approved release serves images but the recipe does not match')
    return True


def capacity_floor(decision):
    """Keep full qualification distinct from an explicitly approved release."""
    if decision.get('status') == 'qualified':
        return 2350210
    if (decision.get('status') == 'approved-provisional'
            and decision.get('approved_by_user') is True
            and decision.get('minimum_kv_tokens') == 2300000
            and isinstance(decision.get('open_gates'), list)
            and decision['open_gates']
            and all(isinstance(g, str) and g.strip() for g in decision['open_gates'])):
        return 2300000
    raise ValueError('production requires qualification or explicit provisional approval with open gates')


def validate_capacity(scrape, minimum_tokens=2350210):
    """Enforce the registered pool floor on every production start/recovery."""
    names = ('flare_total_kv_pages', 'flare_kv_page_tokens', 'flare_total_kv_tokens')
    values = {}
    for name in names:
        rows = [row.split() for row in scrape.splitlines()
                if row.split() and row.split()[0] == name]
        if (len(rows) != 1 or len(rows[0]) != 2 or
                re.fullmatch(r'[0-9]+', rows[0][1]) is None):
            raise ValueError(f'missing or invalid production capacity metric: {name}')
        values[name] = int(rows[0][1])
    pages, page_tokens, tokens = (values[name] for name in names)
    if pages <= 0 or page_tokens <= 0 or pages * page_tokens != tokens:
        raise ValueError('inconsistent production cache geometry')
    if type(minimum_tokens) is not int or minimum_tokens not in (2300000, 2350210):
        raise ValueError('invalid production capacity floor')
    if tokens < minimum_tokens:
        raise CapacityShortfall(tokens, minimum_tokens)
    return values


MEMINFO_KEYS = ('MemTotal', 'MemFree', 'MemAvailable', 'Cached')


def memory_state(meminfo=Path('/proc/meminfo'),
                 min_free=Path('/proc/sys/vm/min_free_kbytes')):
    """Record the inputs that size the KV pool, in kB (KiB) as /proc reports them.

    Flare sizes KV from `MemAvailable` on GB10, and that figure includes
    reclaimable page cache, so an observed pool is only attributable if these
    values are retained beside it. Each field is parsed independently, and the
    function never raises: a missing or malformed source must not fail readiness.
    """
    fields = {}
    try:
        lines = meminfo.read_text().splitlines()
    except (OSError, UnicodeDecodeError):
        lines = []
    for line in lines:
        name, _, rest = line.partition(':')
        if name not in MEMINFO_KEYS:
            continue
        try:
            value = int(rest.split()[0])
        except (ValueError, IndexError):
            continue
        if value < 0:  # a negative size is not a usable sample
            continue
        fields[name + '_kb'] = value
    try:
        fields['min_free_kbytes'] = int(min_free.read_text().strip())
    except (OSError, ValueError):
        pass
    return fields


def presizing_memory(directory=None):
    """Per-rank samples the start script took before rank sizing.

    The pool is negotiated as the smallest capacity any rank can back, so a low
    draw is only explained by both ranks. Returns {} when the unit invocation is
    unknown or the samples were not taken.
    """
    invocation = os.environ.get('INVOCATION_ID', '')
    if re.fullmatch(r'[0-9a-f]{32}', invocation) is None:
        return {}
    directory = Path(directory) if directory else ROOT / 'local' / f'startup-memory-{invocation}'
    state = {}
    for rank in ('head', 'worker'):
        info = directory / f'{rank}-meminfo.txt'
        try:
            if not info.exists():
                continue
        except OSError:
            continue
        state[rank] = memory_state(info, directory / f'{rank}-min-free-kbytes.txt')
    return state


def _runtime_defaults(recipe=None):
    """Derive operational coordinates from recipes/flare-glm53.json without hardcoding."""
    if recipe is None:
        try:
            recipe = load_recipe(RECIPE)
        except (OSError, ValueError, KeyError):
            recipe = {}
    root = Path(recipe.get('runtime_root', '/home/nvidia/b12x-flare'))
    worker_address = recipe.get('worker_address', '192.168.177.11')
    api_port = int(recipe.get('api_port', 8001))
    head_host = recipe.get('head_host', 'spark-a183')
    worker_host = recipe.get('worker_host', 'spark-7829')
    return root, worker_address, api_port, (head_host, worker_host)


ALLOCATE_CACHE_RE = re.compile(
    r'Allocate cache\.\s+.*?(?P<tokens>[0-9]+)\s+KV tokens\s*·\s*'
    r'(?P<slots>[0-9]+)\s+shared snapshot slots\s*·\s*'
    r'limited by\s+(?P<limited_by>[a-zA-Z0-9_-]+)'
)
JOIN_PREFIX_RE = re.compile(r'\[\s*OK\s*\]\s+Join host prefix stores\.\s+(?P<detail>.+?)\s+[0-9.]+s\s*$')
HOST_CACHE_METRIC_RE = re.compile(r'^(flare_host_cache_[a-zA-Z0-9_]+(?:\{[^}]*\})?)\s+([^\s]+)')


def parse_serve_log(text):
    """Extract the latest Allocate cache capacity/limit reason and Join host prefix stores line."""
    allocated = None
    join_store = None
    for line in text.splitlines():
        stripped = line.strip()
        m_alloc = ALLOCATE_CACHE_RE.search(stripped)
        if m_alloc:
            allocated = {
                'raw': stripped,
                'kv_tokens': int(m_alloc.group('tokens')),
                'shared_snapshot_slots': int(m_alloc.group('slots')),
                'limited_by': m_alloc.group('limited_by'),
            }
        m_join = JOIN_PREFIX_RE.search(stripped)
        if m_join:
            join_store = {
                'raw': stripped,
                'detail': m_join.group('detail').strip(),
            }
    result = {}
    if allocated is not None:
        result['allocate_cache'] = allocated
    if join_store is not None:
        result['join_host_prefix_stores'] = join_store
    return result


def parse_host_cache_metrics(scrape):
    """Extract all flare_host_cache_* Prometheus samples when present."""
    samples = {}
    for line in scrape.splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        match = HOST_CACHE_METRIC_RE.match(line)
        if not match:
            continue
        try:
            value = float(match.group(2))
        except ValueError:
            continue
        if math.isfinite(value) and value >= 0:
            samples[match.group(1)] = int(value) if value.is_integer() else value
    return samples


def collect_serve_logs(recipe=None):
    """Best-effort tail parse of serve-rank{0,1}.log on head and worker."""
    root, worker_address, _, _ = _runtime_defaults(recipe)
    out = {}
    head_log = root / 'logs/serve-rank0.log'
    try:
        if head_log.is_file():
            # Read at most the last 256 KiB to stay bounded even on large logs.
            with head_log.open('rb') as handle:
                handle.seek(0, os.SEEK_END)
                size = handle.tell()
                handle.seek(max(0, size - 262144))
                out['head'] = parse_serve_log(handle.read().decode('utf-8', 'replace'))
    except OSError:
        pass
    try:
        worker_tail = subprocess.check_output(
            ['ssh', '-n', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5',
             f'nvidia@{worker_address}',
             f'tail -c 262144 {root}/logs/serve-rank1.log 2>/dev/null || true'],
            text=True, timeout=15)
        if worker_tail:
            out['worker'] = parse_serve_log(worker_tail)
    except (OSError, subprocess.SubprocessError):
        pass
    return out


def wait_memory(recipe, deadline_s=600, probe_fn=None, sleep_fn=time.sleep, clock_fn=time.monotonic):
    """Flare-local two-node memory gate reading thresholds from recipes/flare-glm53.json."""
    _, worker_address, _, _ = _runtime_defaults(recipe)
    free_min_kb = int(recipe['min_free_gib']) * 1024 * 1024
    avail_min_kb = int(recipe['min_available_gib']) * 1024 * 1024

    def default_probe(node):
        if node == 'head':
            return memory_state()
        text = subprocess.check_output(
            ['ssh', '-n', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5',
             f'nvidia@{worker_address}', 'cat /proc/meminfo'],
            text=True, timeout=15)
        fields = {}
        for line in text.splitlines():
            name, _, rest = line.partition(':')
            if name in MEMINFO_KEYS:
                try:
                    value = int(rest.split()[0])
                    if value >= 0:
                        fields[name + '_kb'] = value
                except (ValueError, IndexError):
                    pass
        return fields

    probe = probe_fn or default_probe
    end = clock_fn() + deadline_s
    last = {}
    while True:
        ok = True
        last = {}
        for node in ('head', 'worker'):
            try:
                sample = probe(node)
            except (OSError, subprocess.SubprocessError):
                sample = {}
            last[node] = sample
            if sample.get('MemFree_kb', 0) < free_min_kb or sample.get('MemAvailable_kb', 0) < avail_min_kb:
                ok = False
        if ok:
            h, w = last['head'], last['worker']
            print(
                f"[b12x] memory gate: head {h['MemFree_kb'] // 1048576} GiB free / "
                f"{h['MemAvailable_kb'] // 1048576} GiB avail, "
                f"worker {w['MemFree_kb'] // 1048576} GiB free / "
                f"{w['MemAvailable_kb'] // 1048576} GiB avail",
                flush=True,
            )
            return last
        if clock_fn() >= end:
            raise RuntimeError(f'memory gate not met after {deadline_s}s: {last}')
        sleep_fn(5)


def rank_state(rank, worker_address=None):
    if worker_address is None:
        _, worker_address, _, _ = _runtime_defaults()
    command = ['systemctl', '--user', 'show', f'b12x-flare@{rank}.service',
               '-p', 'ActiveState', '--value']
    if rank:
        command = ['ssh', '-n', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5',
                   f'nvidia@{worker_address}', *command]
    return subprocess.check_output(command, text=True, timeout=15).strip()


def startup_progress(states, started):
    """Allow worker dispatch latency, but never a rank disappearing after start."""
    if len(states) != 2 or len(started) != 2:
        raise ValueError('expected two production ranks')
    for rank, state in enumerate(states):
        if state in ('active', 'activating'):
            started[rank] = True
        elif not (rank == 1 and state == 'inactive' and not started[rank]):
            raise RuntimeError(f'native rank failed during startup: {states}')
    return started


def start_ranks(worker_address=None):
    if worker_address is None:
        _, worker_address, _, _ = _runtime_defaults()
    # Dispatch a fresh worker invocation before readiness can inspect a retained
    # failed state. Type=exec waits only for supervisor exec, not rendezvous.
    subprocess.run(['ssh', '-n', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5',
                    f'nvidia@{worker_address}', 'systemctl', '--user', 'start',
                    'b12x-flare@1.service'], check=True, timeout=20)
    subprocess.run(['systemctl', '--user', 'start', 'b12x-flare@0.service'],
                   check=True, timeout=20)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=(
        'fingerprints', 'verify', 'ready', 'start-ranks',
        'wait-memory', 'runtime-config'))
    parser.add_argument('--rank', type=int, choices=(0, 1), default=0)
    parser.add_argument('--deadline', type=int, default=600)
    args = parser.parse_args()
    base_recipe = load_recipe(RECIPE)
    root, worker_address, api_port, hosts = _runtime_defaults(base_recipe)
    if args.action == 'runtime-config':
        served = serving_recipe(base_recipe)
        arm = served.get('native_arm', 'upstream')
        binary = (root / 'upstream/flare/flare-cli/target/release/flare'
                  if arm == 'upstream' else root / 'native' / arm / 'flare')
        snapshot = (Path(base_recipe['hub_cache'])
                    / f"models--{base_recipe['model'].replace('/', '--')}"
                    / 'snapshots' / base_recipe['checkpoint_revision'])
        try:
            decision = json.loads((root / 'local/production-decision.json').read_text())
        except (OSError, ValueError):
            decision = {}
        print(json.dumps({
            # Same rule as release_serves_images(), which `verify` enforces.
            'image_check': isinstance(decision, dict) and decision.get('image_concurrency') is not None,
            'runtime_root': str(root),
            'worker_address': worker_address,
            'api_port': api_port,
            'head_host': hosts[0],
            'worker_host': hosts[1],
            'snapshot': str(snapshot),
            'flare_binary': str(binary),
        }))
        return
    if socket.gethostname() != hosts[args.rank]:
        raise RuntimeError('unexpected production rank host')
    if args.action == 'wait-memory':
        wait_memory(base_recipe, deadline_s=args.deadline)
        return
    recipe = serving_recipe(base_recipe)
    core_bytes = (root / 'local/accepted-core.json').read_bytes()
    actual = fingerprints(recipe, core_bytes)
    if args.action == 'fingerprints':
        print(json.dumps(actual))
        return
    decision = validate_pin(json.loads((root / 'local/production-pin.json').read_text()),
                 (root / 'local/production-decision.json').read_bytes(), actual, args.rank, root=root)
    release_serves_images(decision, recipe)
    if recipe.get('scheduler_trace', 'off') != 'off':
        raise ValueError('production tracing must be off')
    # Checks the selected native executable, patch, locks, publisher and core.
    serving_command(recipe, args.rank, json.loads(core_bytes))
    if args.action == 'verify':
        print(json.dumps({'rank': args.rank, 'production_pin': 'verified', **actual}))
        return
    if args.rank != 0:
        raise ValueError('only head owns cluster readiness')
    if args.action == 'start-ranks':
        start_ranks(worker_address)
        return
    deadline = time.monotonic() + 900
    started = [False, False]
    while time.monotonic() < deadline:
        states = [rank_state(rank, worker_address) for rank in (0, 1)]
        started = startup_progress(states, started)
        try:
            if states == ['active', 'active'] and flare_healthy(api_port, timeout=3):
                with urllib.request.urlopen(f'http://127.0.0.1:{api_port}/metrics', timeout=5) as metrics:
                    scrape = metrics.read().decode()
                    capacity = validate_capacity(scrape, capacity_floor(decision))
                    host_cache = parse_host_cache_metrics(scrape)
                # Warn only: the hard floors above still decide the start (P0-5).
                release_capacity = capacity_condition(capacity['flare_total_kv_tokens'],
                                                      decision.get('observed_kv_tokens'))
                print(json.dumps({'ranks': states, 'health': 200, 'capacity': capacity,
                                  'memory': memory_state(),
                                  'memory_pre_sizing': presizing_memory(),
                                  'serve_log': collect_serve_logs(base_recipe),
                                  'host_cache': host_cache,
                                  'release_capacity_warning': release_capacity or None,
                                  'release_status': decision['status']}), flush=True)
                return
        except OSError:
            pass
        time.sleep(2)
    raise RuntimeError('Flare production readiness deadline exceeded')


RETRY_EXIT = 75
TERMINAL_EXIT = 78


def run_main():
    """Map a startup outcome onto the unit's restart contract.

    Type=oneshot only permits Restart=on-failure, which restarts on any non-zero
    exit. Therefore every outcome except a validated, budgeted capacity shortfall
    must terminate with TERMINAL_EXIT, so that a retry can only ever be authorised
    by record_failure and a real fault is never masked by a restart.
    """
    try:
        # Keep main()'s own status. Returning 0 unconditionally once turned a
        # "not due" 75 into "due" for the retired rollback dispatcher.
        status = main()
        return status if type(status) is int else 0
    except CapacityShortfall as error:
        from flare_startup_retry import record_failure
        try:
            return record_failure(ROOT / 'local/production-startup-retry',
                                  os.environ.get('INVOCATION_ID', ''),
                                  error.tokens, error.minimum,
                                  memory=presizing_memory())
        except (OSError, ValueError):
            # Failure evidence that cannot be attributed to an invocation is
            # terminal: an unattributable shortfall must not consume retries.
            traceback.print_exc()
            return TERMINAL_EXIT
    except Exception:
        traceback.print_exc()
        return TERMINAL_EXIT


if __name__ == '__main__':
    raise SystemExit(run_main())
