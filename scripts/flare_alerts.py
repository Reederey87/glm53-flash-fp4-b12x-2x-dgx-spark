"""Watchdog observations and one de-duplicated notifier (TODO P0-1, P0-2, P0-5).

Everything here observes. Nothing restarts, stops or edits serving state. A
failed probe becomes a reported observation, never a failed health check.
"""
import http.client
import json
import os
import re
import subprocess
import time
import urllib.request
from pathlib import Path

GIB_KB = 1024 * 1024
# The V deploy guard stops a window at MemFree 1.5 GiB (deploy-kit/guard.sh).
MEMFREE_CRITICAL_KB = 1572864
# Head MemAvailable sat at 2.43 GiB under load on 2026-12-21, so the TODO's first
# 2.5 GiB guess would be raised permanently. P0-6's 7-day minima retune it.
MEMAVAILABLE_WARNING_KB = 2 * GIB_KB
STORE_WARN_FRACTIONS = (0.70, 0.85)
CAPACITY_WARN_FRACTION = 0.95
RAIL_PREFIXES = ('192.168.177.', '192.168.178.')
RAIL_MTU = 9000
RAIL_ERROR_COUNTERS = ('rx_errors', 'tx_errors', 'carrier_changes')
LOG_SCAN_MAX_BYTES = 32 * 1024 * 1024

# Exact messages from Flare a0df39ba (roce.rs, roce_proxy/engine.rs, main.rs) and
# the reports in NVIDIA/hyperflare-inference#1232, #1292 and #1131.
LOG_EVENTS = {
    'roce_fault': re.compile(
        r'sequence space exhausted|transport is poisoned|kernel timed out'
        r'|pause_and_drain timed out|RDMA write to rank \d+ failed', re.IGNORECASE),
    'prefix_store_backlog': re.compile(
        r'backlog is full|HOST_CACHE_STORE_SUBMIT_ERROR|prefix record (?:connection|service)'),
    # Any other runtime drain failure (native replay, rank or coordinator shutdown).
    'drain_failure': re.compile(r'(?<!prefix record service )did not drain'),
    'tool_call_abort': re.compile(r'GLM argument requires a value tag'),
}
FAILURE_COUNTERS = (
    'flare_kv_codec_verification_failures_total',
    'flare_kv_codec_failed_windows_total',
    'flare_host_cache_store_failed_total',
    'flare_host_cache_fetch_failed_total',
)

# One decode-TPS definition shared by the watchdog and the Prometheus rule.
TPS_BASELINE = 40.0
TPS_DROP_FRACTION = 0.20
TPS_FLOOR = TPS_BASELINE * (1.0 - TPS_DROP_FRACTION)
TPS_MIN_ACCEPT_LENGTH = 2.2
TPS_MIN_TOKENS = 100.0
TPS_RULE_WINDOW = '5m'


def tps_alert_expr():
    """The Prometheus form of evaluate_tps_degradation, summed over every width."""
    w = TPS_RULE_WINDOW
    tokens_per_s = TPS_MIN_TOKENS / 300.0
    return (
        f'(\n'
        f'  sum(rate(flare_speculative_emitted_tokens_total{{batch="1"}}[{w}]))\n'
        f'  / clamp_min(sum(rate(flare_speculative_gpu_nanoseconds_total{{batch="1"}}[{w}])) / 1e9, 0.001)\n'
        f') < {TPS_FLOOR:g}\n'
        f'and (1 + sum(rate(flare_accepted_draft_tokens_total[{w}]))\n'
        f'  / clamp_min(sum(rate(flare_draft_request_rounds_total[{w}])), 1e-9)) >= {TPS_MIN_ACCEPT_LENGTH:g}\n'
        f'and sum(rate(flare_speculative_emitted_tokens_total{{batch="1"}}[{w}])) >= {tokens_per_s:.3f}\n'
    )


def parse_size_bytes(text):
    """200G, 200GB and 200GiB all mean 200 GiB here, as close as a threshold needs."""
    match = re.fullmatch(r'([0-9]+(?:\.[0-9]+)?)\s*([KMGT]?)(?:I?B)?', str(text).strip().upper())
    if not match:
        raise ValueError(f'invalid size: {text!r}')
    return int(float(match[1]) * 1024 ** ' KMGT'.index(match[2] or ' '))


def scrape_values(scrape, names):
    """Sum the samples of each named metric across its labels."""
    values = {}
    for line in scrape.splitlines():
        parts = line.rsplit(None, 1)
        if len(parts) != 2 or line.startswith('#'):
            continue
        name = parts[0].split('{', 1)[0]
        if name in names:
            try:
                values[name] = values.get(name, 0.0) + float(parts[1])
            except ValueError:
                continue
    return values


def load_json(path, default):
    try:
        value = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default
    return value if isinstance(value, type(default)) else default


def write_json(path, value):
    path = Path(path)
    tmp = path.with_name(f'.{path.name}.{os.getpid()}.tmp')
    with tmp.open('w') as handle:
        handle.write(json.dumps(value) + '\n')
        handle.flush()
        os.fsync(handle.fileno())
    tmp.replace(path)


def scan_log(path, offset):
    """Count new event lines since offset. The first scan starts at the end."""
    try:
        size = Path(path).stat().st_size
    except OSError:
        # Keep the cursor: restarting at EOF after a transient failure would skip events.
        return ({'log_unreadable': 1} if offset is not None else {}), offset
    if offset is None:
        return {}, size
    if size < offset:  # copytruncate rotation
        offset = 0
    counts = {}
    try:
        with open(path, 'rb') as handle:
            handle.seek(offset)
            data = handle.read(LOG_SCAN_MAX_BYTES)
    except OSError:
        return {'log_unreadable': 1}, offset
    end = offset + len(data)
    if end < size:
        # Over the per-tick cap: skip ahead instead of falling behind forever.
        counts['log_scan_truncated'] = 1
        end = size
    elif not data.endswith(b'\n'):
        # Leave a line still being written for the next tick.
        keep = data.rfind(b'\n') + 1
        data, end = data[:keep], offset + keep
    for line in data.decode('utf-8', 'replace').splitlines():
        for name, pattern in LOG_EVENTS.items():
            if pattern.search(line):
                counts[name] = counts.get(name, 0) + 1
    return counts, end


def meminfo(path='/proc/meminfo'):
    fields = {}
    try:
        for line in Path(path).read_text().splitlines():
            name, _, rest = line.partition(':')
            if name in ('MemFree', 'MemAvailable'):
                fields[name + '_kb'] = int(rest.split()[0])
    except (OSError, ValueError, IndexError):
        pass
    return fields


def store_usage(directory, limit):
    """Apparent bytes of the prefix store, as `du -sb` reports them."""
    if not directory or directory == 'off':
        return None
    if not os.path.isdir(directory):
        raise OSError(f'prefix store {directory} is missing')
    total = 0
    for base, _, files in os.walk(directory):
        for name in files:
            try:
                total += os.lstat(os.path.join(base, name)).st_size
            except OSError:
                continue
    usage = {'bytes': total}
    try:
        usage['limit_bytes'] = parse_size_bytes(limit)
    except ValueError:
        pass
    try:
        stat = os.statvfs(directory)
        usage['fs_free_bytes'] = stat.f_bavail * stat.f_frsize
    except OSError:
        pass
    return usage


def rails(known=(), prefixes=RAIL_PREFIXES, sysfs=Path('/sys/class/net')):
    """Rails found by their IPv4 address, plus every rail seen before.

    A rail that lost its address or its device stays in the result as missing,
    so its alert cannot clear just because it vanished.
    """
    out = subprocess.run(['ip', '-o', '-4', 'addr', 'show'], capture_output=True, check=True,
                         text=True, timeout=5).stdout
    addressed = set()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) > 3 and parts[2] == 'inet' and parts[3].startswith(prefixes):
            addressed.add(parts[1])
    rows = {}
    for name in sorted(addressed | set(known)):
        base = sysfs / name
        if not base.exists():
            rows[name] = {'operstate': 'missing', 'mtu': None, 'has_address': False}
            continue
        row = {'operstate': (base / 'operstate').read_text().strip(),
               'mtu': int((base / 'mtu').read_text()), 'has_address': name in addressed}
        for counter in RAIL_ERROR_COUNTERS + ('rx_dropped', 'tx_dropped'):
            source = base / counter if counter == 'carrier_changes' else base / 'statistics' / counter
            row[counter] = int(source.read_text())
        rows[name] = row
    if len(rows) < len(prefixes):
        raise ValueError(f'expected {len(prefixes)} rails, found {sorted(rows)}')
    return rows


def node_sample(root, rank, recipe, state_dir, commit=True):
    """Per-rank observations. Log offsets and rail counters persist between ticks.

    commit=False is for manual diagnostics: it reports without moving the cursors,
    so it cannot swallow events the watchdog has not announced yet.
    """
    state_dir = Path(state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    state_path = state_dir / f'node-rank{rank}.json'
    previous = load_json(state_path, {})
    sample = {'rank': rank, 'memory': meminfo()}
    events, offset = scan_log(Path(root) / 'logs' / f'serve-rank{rank}.log',
                              previous.get('log_offset'))
    sample['log_events'] = events
    try:
        sample['store'] = store_usage(recipe.get('prefix_cache_disk'),
                                      recipe.get('prefix_cache_disk_limit'))
    except OSError:
        sample['store'], sample['store_error'] = None, True
    try:
        current = rails(known=previous.get('rails', {}).keys())
    except (OSError, ValueError, subprocess.SubprocessError):
        current, sample['rails_error'] = None, True
    if current is not None:
        before = previous.get('rails', {})
        for name, row in current.items():
            old = before.get(name, {})
            row['error_delta'] = sum(max(0, row[c] - old[c]) for c in RAIL_ERROR_COUNTERS
                                     if isinstance(row.get(c), int) and isinstance(old.get(c), int))
        sample['rails'] = current
    if commit:
        write_json(state_path, {'log_offset': offset,
                                'rails': current if current is not None else previous.get('rails', {})})
    return sample


def node_conditions(sample):
    """Turn one rank sample into (conditions, events), keyed by stable names."""
    rank = sample.get('rank')
    conditions, events = {}, {}
    memory = sample.get('memory') or {}
    free, available = memory.get('MemFree_kb'), memory.get('MemAvailable_kb')
    if free is not None and free < MEMFREE_CRITICAL_KB:
        conditions[f'memfree_critical_rank{rank}'] = f'MemFree {free // 1024} MiB < 1536 MiB'
    if available is not None and available <= MEMAVAILABLE_WARNING_KB:
        conditions[f'memavailable_low_rank{rank}'] = f'MemAvailable {available // 1024} MiB <= 2048 MiB'
    store = sample.get('store') or {}
    if store.get('limit_bytes'):
        used = store['bytes'] / store['limit_bytes']
        level = max((f for f in STORE_WARN_FRACTIONS if used >= f), default=None)
        if level is not None:
            conditions[f'prefix_store_{round(level * 100)}pct_rank{rank}'] = (
                f'prefix store {store["bytes"] / 2**30:.1f} GiB = {used:.0%} of the limit')
    for name, row in (sample.get('rails') or {}).items():
        if (row.get('operstate') != 'up' or row.get('mtu') != RAIL_MTU
                or row.get('has_address') is False):
            conditions[f'rail_down_{name}_rank{rank}'] = (
                f'{name} {row.get("operstate")} mtu {row.get("mtu")}'
                + ('' if row.get('has_address', True) else ' without its rail address'))
        if row.get('error_delta'):
            events[f'rail_errors_{name}_rank{rank}'] = f'{name} +{row["error_delta"]} errors/carrier changes'
    for name, count in (sample.get('log_events') or {}).items():
        events[f'{name}_rank{rank}'] = f'{count} new log line(s)'
    if sample.get('scan_error') or sample.get('rails_error') or sample.get('store_error'):
        failed = [k for k in ('scan_error', 'rails_error', 'store_error') if sample.get(k)]
        conditions[f'probe_error_rank{rank}'] = 'node probe failed: ' + ', '.join(failed)
    return conditions, events


def counter_events(previous, current):
    """A failure counter that grew between scrapes; a reset only re-baselines."""
    events = {}
    for name in FAILURE_COUNTERS:
        before, after = previous.get(name), current.get(name)
        if before is not None and after is not None and after > before:
            events[name] = f'+{after - before:g}'
    return events


def capacity_condition(scrape_tokens, observed_tokens):
    """Release-relative pool warning. The hard floors stay in flare_production.

    Never raises: a legacy or malformed baseline only disables the warning.
    """
    if (type(observed_tokens) is not int or observed_tokens <= 0
            or type(scrape_tokens) is not int or scrape_tokens < 0):
        return {}
    # Integer arithmetic: no float overflow for any JSON integer.
    if 100 * scrape_tokens < round(CAPACITY_WARN_FRACTION * 100) * observed_tokens:
        return {'kv_pool_below_release': (
            f'{int(scrape_tokens)} KV tokens < 95% of the release\'s {int(observed_tokens)}')}
    return {}


def read_endpoint(path):
    try:
        url = Path(path).read_text().strip()
    except OSError:
        return None
    return url if url.startswith(('https://', 'http://')) else None


def post(url, title, body, timeout=5):
    request = urllib.request.Request(url, body.encode(), {
        'Title': title, 'Priority': 'high', 'Content-Type': 'text/plain; charset=utf-8'})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        response.read()


def notify(state_path, conditions, events, *, endpoint=None, host='spark-a183',
           sender=post, now=None):
    """Announce raised and cleared conditions and new events, once each.

    The journal line is always written. A failed delivery keeps the change
    pending, so the next tick retries it instead of dropping it.
    """
    now = time.time() if now is None else now
    state = load_json(state_path, {})
    announced = state.get('announced', {})
    pending = state.get('pending_events', [])
    raised = {k: v for k, v in conditions.items() if k not in announced}
    cleared = sorted(k for k in announced if k not in conditions)
    pending = (pending + [f'{k}: {v}' for k, v in sorted(events.items())])[-20:]
    if not (raised or cleared or pending):
        return None
    lines = ([f'RAISED {k}: {v}' for k, v in sorted(raised.items())]
             + [f'CLEARED {k}' for k in cleared] + [f'EVENT {e}' for e in pending])
    message = {'alert': True, 'time': int(now), 'lines': lines}
    # The journal line comes first, so a stalled push cannot lose the record.
    print(json.dumps(message), flush=True)
    delivered = endpoint is None
    if endpoint is not None:
        try:
            sender(endpoint, f'Flare GLM-5.3 on {host}', '\n'.join(lines))
            delivered = True
        except (OSError, ValueError, http.client.HTTPException) as error:
            message['delivery_error'] = repr(error)
            print(json.dumps({'alert_delivery_error': repr(error), 'time': int(now)}), flush=True)
    if delivered:
        state = {'announced': dict(conditions), 'pending_events': []}
    else:
        state = {'announced': announced, 'pending_events': pending}
    write_json(state_path, state)
    return message
