"""Head-only production health checks with persistent, bounded recovery.

The production owner remains active after startup and owns both native ranks.
Stopping that owner manually prevents healing. A failed startup requires operator
attention or the pre-armed production rollback; this watchdog never starts an
inactive/failed owner or resets systemd's failure counters.
"""
import fcntl
import json
import math
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request

import flare_alerts as alerts
from flare_candidate import RECIPE, load_recipe
from flare_production import _runtime_defaults
from flare_run import flare_healthy, serving_recipe

ROOT = Path('/home/nvidia/b12x-flare')
OWNER = 'b12x-flare-production.service'
PROXY = 'b12x-flare-tailscale.service'
WINDOW = 21600
MAX_HEALS = 3
LOG_MAX_BYTES = 100 * 1024 * 1024
LOG_KEEP = 5
BATCH1_EMITTED_RE = re.compile(r'^flare_speculative_emitted_tokens_total\{[^}]*batch="1"[^}]*\}\s+([^\s]+)$')
BATCH1_GPU_NS_RE = re.compile(r'^flare_speculative_gpu_nanoseconds_total\{[^}]*batch="1"[^}]*\}\s+([^\s]+)$')
SIMPLE_COUNTER_RE = re.compile(r'^(flare_accepted_draft_tokens_total|flare_draft_request_rounds_total)\s+([^\s]+)$')


def rotate_log_copytruncate(path, max_bytes=LOG_MAX_BYTES, keep=LOG_KEEP):
    """Bound append-only systemd log files safely via copytruncate without root."""
    path = Path(path)
    try:
        size = path.stat().st_size
    except OSError:
        return False
    if size <= max_bytes:
        return False
    for idx in range(keep, 1, -1):
        src = Path(f'{path}.{idx - 1}')
        dst = Path(f'{path}.{idx}')
        if src.exists():
            src.replace(dst)
    dst1 = Path(f'{path}.1')
    tmp = Path(f'{path}.1.tmp')
    shutil.copyfile(path, tmp)
    tmp.replace(dst1)
    with path.open('r+b') as handle:
        handle.truncate(0)
    return True


def parse_tps_counters(scrape):
    """Extract cumulative batch-1 speculative emitted tokens, GPU ns, and acceptance counters."""
    emitted = 0.0
    gpu_ns = 0.0
    accepted = 0.0
    drafts = 0.0
    saw_spec = False
    for line in scrape.splitlines():
        s = line.strip()
        if not s or s.startswith('#'):
            continue
        m_e = BATCH1_EMITTED_RE.match(s)
        if m_e:
            emitted += float(m_e.group(1))
            saw_spec = True
            continue
        m_g = BATCH1_GPU_NS_RE.match(s)
        if m_g:
            gpu_ns += float(m_g.group(1))
            saw_spec = True
            continue
        m_c = SIMPLE_COUNTER_RE.match(s)
        if m_c:
            if m_c.group(1) == 'flare_accepted_draft_tokens_total':
                accepted += float(m_c.group(2))
            else:
                drafts += float(m_c.group(2))
    if not saw_spec:
        return None
    return {'emitted': emitted, 'gpu_ns': gpu_ns, 'accepted': accepted, 'drafts': drafts}


def evaluate_tps_degradation(prev, curr, *, baseline_tps=alerts.TPS_BASELINE,
                             drop_fraction=alerts.TPS_DROP_FRACTION,
                             min_accept_len=alerts.TPS_MIN_ACCEPT_LENGTH,
                             min_tokens=alerts.TPS_MIN_TOKENS):
    """Passive read-only detector for GB10 steady-TPS decay (docs/65) at healthy acceptance."""
    if not prev or not curr:
        return None
    d_emit = curr['emitted'] - prev['emitted']
    d_ns = curr['gpu_ns'] - prev['gpu_ns']
    d_acc = curr['accepted'] - prev['accepted']
    d_drafts = curr['drafts'] - prev['drafts']
    if d_emit < min_tokens or d_ns <= 0 or d_drafts <= 0 or d_acc < 0:
        return None
    tps = d_emit / (d_ns * 1e-9)
    accept_len = 1.0 + d_acc / d_drafts
    threshold = baseline_tps * (1.0 - drop_fraction)
    degraded = tps < threshold and accept_len >= min_accept_len
    return {
        'batch1_gpu_tok_s': round(tps, 2),
        'accept_length': round(accept_len, 3),
        'delta_tokens': int(d_emit),
        'threshold_tok_s': round(threshold, 2),
        'degraded': degraded,
    }


def decision(ledger, now, *, enabled, owner, healthy, maintenance=False):
    """Return an action and next ledger; invalid state fails closed."""
    if ledger.get('schema') != 1 or type(ledger.get('pending')) is not int:
        raise ValueError('invalid watchdog ledger')
    attempts = ledger.get('attempts')
    if (not isinstance(attempts, list) or not math.isfinite(now) or
            any(type(t) not in (int, float) or not math.isfinite(t) or t < 0 for t in attempts) or
            not 0 <= ledger['pending'] <= 2):
        raise ValueError('invalid watchdog history')
    # Future timestamps survive a backward clock adjustment and still consume
    # budget. Never treat a clock rollback as permission for extra restarts.
    next_state = {'schema': 1, 'pending': ledger['pending'],
                  'attempts': [t for t in attempts if t > now - WINDOW]}
    if maintenance or not enabled or owner != 'active':
        next_state['pending'] = 0
        return 'skip', next_state
    if healthy:
        next_state['pending'] = 0
        return 'healthy', next_state
    next_state['pending'] = min(2, next_state['pending'] + 1)
    if next_state['pending'] < 2:
        return 'observe', next_state
    if len(next_state['attempts']) >= MAX_HEALS:
        return 'budget_exhausted', next_state
    next_state['pending'] = 0
    next_state['attempts'].append(now)
    return 'try_restart', next_state


def command(argv):
    return subprocess.run(argv, check=True, capture_output=True, text=True,
                          timeout=15).stdout.strip()


def state(unit, peer=False, worker_address=None):
    if peer and worker_address is None:
        _, worker_address, _, _ = _runtime_defaults()
    args = ['systemctl', '--user', 'show', unit, '-p', 'ActiveState', '--value']
    if peer:
        args = ['ssh', '-n', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5',
                f'nvidia@{worker_address}', *args]
    return command(args)


def save(path, value):
    tmp = path.with_suffix('.tmp')
    with tmp.open('w') as output:
        json.dump(value, output)
        output.write('\n')
        output.flush()
        os.fsync(output.fileno())
    tmp.replace(path)
    for directory in (path.parent, path.parent.parent):
        directory_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)


def ensure_proxy(enabled):
    """Keep the tailnet proxy up; a failed start job used to fail it permanently.

    The proxy previously used Requires= on the owner, so a failed production start
    failed the proxy too and nothing retried it. This is a plain start, not a
    ledgered recovery: it is idempotent and costs nothing when already active.
    """
    if not enabled:
        return 'disabled_owner'
    try:
        if subprocess.run(['systemctl', '--user', 'is-enabled', '--quiet', PROXY],
                          timeout=10).returncode != 0:
            return 'not_enabled'
        if state(PROXY) == 'active':
            return 'active'
        command(['systemctl', '--user', 'start', '--no-block', PROXY])
        return 'started'
    except (OSError, subprocess.SubprocessError):
        return 'error'


def native_uptime(rank):
    """Find the native child inside the rank unit, excluding uv and the supervisor."""
    unit = f'b12x-flare@{rank}.service'
    group = command(['systemctl', '--user', 'show', unit, '-p', 'ControlGroup', '--value'])
    if not group or not group.endswith('/' + unit):
        return None
    pids = (Path('/sys/fs/cgroup') / group.lstrip('/') / 'cgroup.procs').read_text().split()
    for pid in pids:
        try:
            proc = Path('/proc') / pid
            if (proc / 'comm').read_text().strip() != 'flare':
                continue
            # Field 22 is the start tick. The comm field can contain spaces.
            ticks = int((proc / 'stat').read_text().rsplit(')', 1)[1].split()[19])
            return max(0, int(time.clock_gettime(time.CLOCK_BOOTTIME) - ticks / os.sysconf('SC_CLK_TCK')))
        except FileNotFoundError:
            continue
    return None


def roce_sample(root, rank):
    phrase = 'sequence space exhausted'
    log = root / 'logs' / f'serve-rank{rank}.log'
    hit = subprocess.run(['grep', '-Fiq', phrase, str(log)], timeout=4, capture_output=True)
    # Message text is not indexed, so an unscoped --grep reads the whole boot's journal; on the
    # worker that passed the 4 s budget (scan_error since 2026-12-16). The exact unit name is an
    # indexed match. The rank's output itself goes to the log file above (StandardOutput=append).
    journal = subprocess.run(['journalctl', '--user', '-b', '-u', f'b12x-flare@{rank}.service',
                              '--no-pager', '-q', '-n', '1',
                              '-g', phrase, '--case-sensitive=no', '-o', 'cat'],
                             timeout=4, capture_output=True)
    exhausted = hit.returncode == 0 or bool(journal.stdout)
    sample = {'rank': rank, 'sequence_exhausted': exhausted}
    if hit.returncode not in (0, 1) or journal.returncode not in (0, 1) or journal.stderr:
        sample['scan_error'] = True
    try:
        uptime = native_uptime(rank)
    except (OSError, ValueError, subprocess.SubprocessError):
        uptime = None
    sample['process_uptime_seconds'] = uptime
    if exhausted:
        sample['severity'] = 'CRITICAL'
        sample['recommendation'] = 'RoCE sequence limit reached, inspect both ranks'
    elif uptime is not None and uptime > 7 * 86400:
        sample['severity'] = 'WARNING'
        sample['recommendation'] = 'Schedule a planned two-rank restart'
    return sample


def node_report(root, rank, commit=True):
    """RoCE sample plus memory, prefix store, rails and new log events (P0-1, P0-2)."""
    sample = roce_sample(root, rank)
    try:
        recipe = serving_recipe(load_recipe(RECIPE))
        sample.update(alerts.node_sample(root, rank, recipe,
                                         Path(root) / 'local/production-watchdog', commit=commit))
    except Exception:  # an observation must never fail the watchdog
        sample['scan_error'] = True
    return sample


def roce_report(root, worker_address, commit=True):
    """Passive evidence only. A bad probe must never count as failed health."""
    rows = []
    for rank in (0, 1):
        try:
            if rank == 0:
                sample = node_report(root, rank, commit)
            else:
                sample = json.loads(command([
                    'ssh', '-n', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5',
                    f'nvidia@{worker_address}', '/home/nvidia/.local/bin/uv', 'run',
                    '--offline', '--no-project', '--python', '/usr/bin/python3',
                    str(Path(__file__).resolve()), '--roce-rank', '1',
                    *([] if commit else ['--no-commit'])]))
                if not isinstance(sample, dict) or sample.get('rank') != rank:
                    raise ValueError('invalid worker report')
        except Exception:  # an observation must never fail the watchdog
            sample = {'rank': rank, 'scan_error': True}
        rows.append(sample)
    return rows


def watch_conditions(*, owner, action, healthy, scrape, roce, tps_status, directory, root,
                     dispatch=None):
    """Collect alert conditions and one-shot events for the notifier."""
    conditions, events = {}, {}
    if owner in ('failed', 'inactive'):
        conditions['owner_not_active'] = f'production owner is {owner} without the maintenance marker'
    if action == 'budget_exhausted':
        conditions['restart_budget_exhausted'] = f'{MAX_HEALS} restarts used in {WINDOW // 3600} h'
    if dispatch is not None:
        events['restart_dispatched'] = dispatch
    if healthy and scrape is None:
        conditions['metrics_fetch_failed'] = '/metrics did not answer'
    announced = alerts.load_json(directory / 'alerts.json', {}).get('announced', {})
    for sample in roce:
        # RoCE faults come from the incremental log scan (events). The older sticky
        # sequence_exhausted flag can match an earlier run, so it is not a condition.
        found, happened = alerts.node_conditions(sample)
        # A failed probe keeps what was raised from it, rather than reporting a recovery
        # nobody observed: the whole rank, or just its store or rail part.
        suffix = f'_rank{sample.get("rank")}'
        held = (('',) if sample.get('scan_error') and 'memory' not in sample else ()) + \
            (('prefix_store_',) if sample.get('store_error') else ()) + \
            (('rail_',) if sample.get('rails_error') else ())
        found.update({k: v for k, v in announced.items()
                      if k.endswith(suffix) and k.startswith(held) and held})
        conditions.update(found)
        events.update(happened)
    counters_path = directory / 'counters.json'
    previous = alerts.load_json(counters_path, {})
    if tps_status is not None and tps_status.get('degraded'):
        conditions['decode_tps_degraded'] = (
            f"batch-1 {tps_status['batch1_gpu_tok_s']} tok/s < {tps_status['threshold_tok_s']}")
    elif tps_status is None and 'decode_tps_degraded' in previous.get('held', {}):
        conditions['decode_tps_degraded'] = previous['held']['decode_tps_degraded']
    if scrape is not None:
        current = alerts.scrape_values(scrape, set(alerts.FAILURE_COUNTERS) | {'flare_total_kv_tokens'})
        events.update(alerts.counter_events(previous.get('values', {}), current))
        try:
            decision = json.loads((root / 'local/production-decision.json').read_text())
        except (OSError, ValueError):
            decision = {}
        tokens = current.get('flare_total_kv_tokens')
        tokens = int(tokens) if isinstance(tokens, float) and math.isfinite(tokens) else None
        baseline = decision.get('observed_kv_tokens') if isinstance(decision, dict) else None
        conditions.update(alerts.capacity_condition(tokens, baseline))
        previous['values'] = current
    previous['held'] = {k: v for k, v in conditions.items() if k == 'decode_tps_degraded'}
    alerts.write_json(counters_path, previous)
    return conditions, events


def main():
    root, worker_address, api_port, hosts = _runtime_defaults()
    if socket.gethostname() != hosts[0]:
        raise RuntimeError('production watchdog runs only on the head')
    directory = root / 'local/production-watchdog'
    directory.mkdir(exist_ok=True)
    with (directory / 'lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        path = directory / 'state.json'
        ledger = json.loads(path.read_text()) if path.exists() else {
            'schema': 1, 'pending': 0, 'attempts': []}
        owner = state(OWNER)
        enabled = subprocess.run(['systemctl', '--user', 'is-enabled', '--quiet', OWNER],
                                 timeout=10).returncode == 0
        maintenance = (root / 'local/production-maintenance').exists()
        healthy = False
        tps_status = None
        scrape = None
        if enabled and owner == 'active' and not maintenance:
            try:
                ranks = [state('b12x-flare@0.service'),
                         state('b12x-flare@1.service', True, worker_address)]
                healthy = ranks == ['active', 'active'] and flare_healthy(api_port, timeout=8)
            except (OSError, subprocess.SubprocessError):
                pass
            if healthy:
                # Passive read-only decode-TPS degradation check (docs/65).
                try:
                    with urllib.request.urlopen(f'http://127.0.0.1:{api_port}/metrics', timeout=5) as m_resp:
                        scrape = m_resp.read().decode()
                    curr = parse_tps_counters(scrape)
                    tps_path = directory / 'tps_sample.json'
                    prev = json.loads(tps_path.read_text()) if tps_path.exists() else None
                    if curr is not None:
                        tps_status = evaluate_tps_degradation(prev, curr)
                        # Reset baseline if counters reset (service restarted) or window evaluated.
                        reset = prev is None or any(curr[k] < prev.get(k, 0) for k in curr)
                        if reset or tps_status is not None:
                            save(tps_path, curr)
                except (OSError, ValueError, json.JSONDecodeError):
                    pass
        roce = roce_report(root, worker_address) if not maintenance and enabled else []
        # Bound serve-rank{0,1}.log disk growth via copytruncate (best-effort).
        rotated = {'head': False, 'worker': False}
        try:
            rotated['head'] = rotate_log_copytruncate(root / 'logs/serve-rank0.log')
        except OSError:
            pass
        try:
            # Check worker log size cheaply; only invoke python copytruncate when > LOG_MAX_BYTES.
            out = subprocess.check_output(
                ['ssh', '-n', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5',
                 f'nvidia@{worker_address}',
                 f'stat -c %s {root}/logs/serve-rank1.log 2>/dev/null || echo 0'],
                text=True, timeout=10).strip()
            if out.isdigit() and int(out) > LOG_MAX_BYTES:
                subprocess.run(
                    ['ssh', '-n', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5',
                     f'nvidia@{worker_address}',
                     '/home/nvidia/.local/bin/uv', 'run', '--offline', '--no-project',
                     '--python', '/usr/bin/python3', 'python', '-c',
                     f"import sys; sys.path.insert(0, '{root}/scripts'); "
                     f"from flare_watchdog import rotate_log_copytruncate; "
                     f"rotate_log_copytruncate('{root}/logs/serve-rank1.log')"],
                    timeout=30, check=False)
                rotated['worker'] = True
        except (OSError, subprocess.SubprocessError):
            pass

        action, updated = decision(ledger, time.time(), enabled=enabled, owner=owner,
                                   healthy=healthy, maintenance=maintenance)
        # Persist the attempt before dispatch, including failed dispatches. A
        # crash or reboot must not erase an already consumed recovery attempt.
        proxy = ensure_proxy(enabled and not maintenance)
        save(path, updated)
        report = {'action': action, 'owner': owner, 'healthy': healthy,
                  'proxy': proxy, 'roce': roce, 'attempts_in_window': len(updated['attempts'])}
        if any(rotated.values()):
            report['rotated_logs'] = rotated
        if tps_status is not None:
            report['decode_tps'] = tps_status
        print(json.dumps(report), flush=True)
        # Recovery first: nothing passive may delay or suppress a consumed attempt.
        dispatch = None
        if action == 'try_restart':
            # Unlike restart/start, try-restart will not resurrect an owner
            # stopped by the operator between observation and dispatch.
            try:
                command(['systemctl', '--user', 'try-restart', '--no-block', OWNER])
                dispatch = 'watchdog dispatched try-restart'
            except (OSError, subprocess.SubprocessError) as error:
                dispatch = f'try-restart dispatch failed: {error!r}'
                failure = error
            else:
                failure = None
        if enabled and not maintenance:
            try:
                conditions, events = watch_conditions(
                    owner=owner, action=action, healthy=healthy, scrape=scrape, roce=roce,
                    tps_status=tps_status, directory=directory, root=root, dispatch=dispatch)
                alerts.notify(directory / 'alerts.json', conditions, events,
                              endpoint=alerts.read_endpoint(root / 'local/alert-endpoint'),
                              host=hosts[0])
            except Exception as error:  # alerts observe; they never fail the watchdog
                print(json.dumps({'alert_error': repr(error)}), flush=True)
        if action == 'try_restart' and failure is not None:
            raise failure


if __name__ == '__main__':
    if sys.argv[1:3] in (['--roce-rank', '0'], ['--roce-rank', '1']) and sys.argv[3:] in ([], ['--no-commit']):
        print(json.dumps(node_report(ROOT, int(sys.argv[2]), commit=sys.argv[3:] == [])))
    elif sys.argv[1:] == ['--roce-report']:
        # Manual diagnostics read without moving the watchdog's cursors.
        root, worker, _, _ = _runtime_defaults()
        print(json.dumps(roce_report(root, worker, commit=False)))
    elif sys.argv[1:]:
        raise SystemExit('unknown watchdog arguments')
    else:
        main()
