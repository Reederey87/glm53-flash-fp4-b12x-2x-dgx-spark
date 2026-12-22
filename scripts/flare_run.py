"""Candidate-only preparation/serving lifecycle; invoked by user systemd units."""
import argparse
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
import hashlib
from http.client import HTTPException
import json
import os
import re
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import time
import urllib.request
import uuid

from flare_candidate import (
    DURATION_SPEC_RE, RECIPE, blockers, inspect_host, load_recipe,
    parse_size_bytes, render, reviewed_stack, serving_reserve_gib,
)
from flare_config import ALLOWED_ENV_KEYS, apply_env_ledger
from flare_refresh_stack import RELEASES
from flare_provenance import (
    VISION_FLARE, VISION_PATCH, VISION_SOURCE, export_fixes, export_receipt, sha256,
    verify_export_receipt, vision_patch,
)


def flare_healthy(port, *, timeout):
    """A sleeping Flare process can return 200 but cannot serve generations."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=timeout) as response:
            if response.status != 200:
                return False
            data = response.read(4097)
            if len(data) > 4096:
                return False
            body = json.loads(data)
    except (OSError, HTTPException, ValueError, RecursionError):
        return False
    return isinstance(body, dict) and body.get("status") == "ok"


def serving_recipe(recipe):
    """Read explicit serving arms from the append-only ledger without shell evaluation."""
    ledger = Path(recipe["runtime_root"]) / ".env"
    text = ledger.read_text() if ledger.exists() else ""
    return apply_env_ledger(recipe, text)


def check_prefix_cache_disk_headroom(recipe, disk_usage_fn=shutil.disk_usage):
    """Ensure prefix-cache disk directory exists and has >= 2x limit free space."""
    disk_dir = recipe.get("prefix_cache_disk")
    if not disk_dir or disk_dir == "off":
        return
    path = Path(disk_dir)
    path.mkdir(parents=True, exist_ok=True)
    limit_str = recipe.get("prefix_cache_disk_limit")
    if limit_str:
        limit_bytes = parse_size_bytes(limit_str)
        free_bytes = disk_usage_fn(path).free
        if free_bytes < 2 * limit_bytes:
            raise RuntimeError(
                f"prefix-cache disk headroom too low at {path}: "
                f"{free_bytes // (1 << 30)} GiB free < 2x limit ({2 * limit_bytes // (1 << 30)} GiB)"
            )


# Reviewed serving binaries for an exporter revision (TODO P1-3, council D2, 2026-12-21). A refreshed export normally
# runs only on a binary of its exporter revision; each extra pairing below was checked to keep the payload format (2),
# the contract versions (1-3), core ABI 6 and RoCE proxy ABI 15 of that exporter. Each paired binary lists the patches
# it may carry: None is the stock binary, a path is a reviewed patch (its bytes are checked against MANIFEST.json).
REVIEWED_PAIRINGS = {
    # stack-075 exporter (v0.7.5+1) -> Flare v0.7.8, wire layout 13: stock, or with the ported cap (owner 2026-12-22).
    "a0df39ba0943e6fa75072600f3da433b0c1167f5": {
        "4c89a8c92da7b4f54bf927141b76bcf8487c9c3d": frozenset({None, "patches/flare-078-mixed-prefill-cap.patch"}),
    },
}
PATCH_FIELDS = ("patch_path", "patch_sha256", "trace_patch_sha256", "trace_schema", "supports_mixed_prefill_cap")


def arm_patch(data):
    """None for a stock manifest (no patch or capability field, even null); the patch path for a cap-patch arm
    (path, digest and cap support set, nothing else); "unreviewed" for any other combination."""
    present = {k for k in PATCH_FIELDS if k in data}
    if not present:
        return None
    if (present == {"patch_path", "patch_sha256", "supports_mixed_prefill_cap"}
            and data["supports_mixed_prefill_cap"] is True and isinstance(data["patch_path"], str)
            and isinstance(data["patch_sha256"], str)):
        return data["patch_path"]
    return "unreviewed"


def serves_exporter(binary_revision, exporter_revision, patch):
    """The binary may serve a refreshed export of exporter_revision."""
    if binary_revision == exporter_revision:
        return True
    return patch in REVIEWED_PAIRINGS.get(exporter_revision, {}).get(binary_revision, frozenset())


def verify_native_arm(recipe, command):
    """Verify an immutable host-policy or upstream-refreshed binary without replacing the pinned exporter."""
    arm = recipe.get("native_arm", "upstream")
    refreshed = recipe.get("vision") or reviewed_stack(recipe)
    if arm == "upstream":
        if refreshed:
            raise ValueError("refreshed export requires a verified native arm of the exporter revision")
        return
    root = Path(recipe["runtime_root"]).resolve()
    directory = root / "native" / arm
    manifest = directory / "manifest.json"
    binary = directory / "flare"
    if any(not path.resolve().is_relative_to(directory) for path in (manifest, binary)):
        raise ValueError("native arm files must remain in their immutable directory")
    if hashlib.sha256(manifest.read_bytes()).hexdigest() != arm:
        raise ValueError("native arm manifest digest mismatch")
    data = json.loads(manifest.read_text())
    kind = data.get("kind")
    if data.get("schema") != 1 or kind not in ("prefill-latency", "upstream-binary-refresh"):
        raise ValueError("unsupported native arm manifest")
    if refreshed and (kind != "upstream-binary-refresh"
                      or not serves_exporter(data.get("flare_binary_revision"), recipe["flare_revision"],
                                             arm_patch(data))
                      or not reviewed_stack(recipe)):
        raise ValueError("refreshed export requires a verified native arm of the exporter revision")
    if kind == "prefill-latency":
        if data.get("flare_revision") != recipe["flare_revision"]:
            raise ValueError("native arm source revision mismatch")
        patch = root / "qualification/flare-prefill-latency.patch"
        if hashlib.sha256(patch.read_bytes()).hexdigest() != data.get("patch_sha256"):
            raise ValueError("native arm patch digest mismatch")
        trace_digest = data.get("trace_patch_sha256")
        if trace_digest is not None:
            trace_patch = root / "qualification/flare-scheduler-trace.patch"
            if hashlib.sha256(trace_patch.read_bytes()).hexdigest() != trace_digest:
                raise ValueError("native arm trace patch digest mismatch")
        if recipe.get("scheduler_trace", "off") != "off" and (not trace_digest or data.get("trace_schema") != 1):
            raise ValueError("native arm lacks the qualified trace contract")
        for name in ("helios/Cargo.lock", "flare-cli/Cargo.lock"):
            actual = hashlib.sha256((root / "upstream/flare" / name).read_bytes()).hexdigest()
            if data.get("lock_sha256", {}).get(name) != actual:
                raise ValueError("native arm dependency lock mismatch")
    else:
        revision = data.get("flare_binary_revision")
        if (not isinstance(revision, str) or len(revision) != 40
                or any(c not in "0123456789abcdef" for c in revision)):
            raise ValueError("upstream binary refresh requires a 40-character flare_binary_revision")
        if recipe.get("scheduler_policy", "balanced") == "latency":
            raise ValueError("upstream binary refresh does not support the custom latency policy")
        if recipe.get("scheduler_trace", "off") != "off":
            raise ValueError("upstream binary refresh does not support custom scheduler tracing")
        locks = data.get("lock_sha256")
        if not isinstance(locks, dict):
            raise ValueError("upstream binary refresh lock_sha256 must be a mapping")
        for name in ("helios/Cargo.lock", "flare-cli/Cargo.lock"):
            digest = locks.get(name)
            if (not isinstance(digest, str) or len(digest) != 64
                    or any(c not in "0123456789abcdef" for c in digest)):
                raise ValueError(f"upstream binary refresh missing valid lock digest for {name}")
        patch_rel = data.get("patch_path")
        patch_digest = data.get("patch_sha256")
        if patch_rel is not None or patch_digest is not None:
            if not isinstance(patch_rel, str) or not isinstance(patch_digest, str):
                raise ValueError("native arm patch metadata incomplete")
            patch_file = (root / patch_rel).resolve()
            if not patch_file.is_relative_to(root) or not patch_file.is_file():
                raise ValueError("native arm patch path escapes runtime_root or is missing")
            if hashlib.sha256(patch_file.read_bytes()).hexdigest() != patch_digest:
                raise ValueError("native arm patch digest mismatch")
            catalog = json.loads((root / "patches/MANIFEST.json").read_text())
            matches = [p for p in catalog["patches"] if p["path"] == patch_rel]
            if (catalog.get("schema") != 1 or len(matches) != 1
                    or matches[0]["sha256"] != patch_digest
                    or matches[0].get("flare_binary_revision", revision) != revision
                    or ((revision in RELEASES or any(revision in paired for paired in REVIEWED_PAIRINGS.values()))
                        and "flare_binary_revision" not in matches[0])):
                raise ValueError("native arm patch path or digest differs from MANIFEST.json")
        if recipe.get("scheduler_mixed_prefill_max_tokens") is not None and not data.get("supports_mixed_prefill_cap"):
            raise ValueError("native arm does not declare mixed prefill cap support")
    if hashlib.sha256(binary.read_bytes()).hexdigest() != data.get("binary_sha256"):
        raise ValueError("native arm binary digest mismatch")
    if str(binary) != command[0]:
        raise ValueError("native arm executable path mismatch")


def serving_command(recipe, rank, state):
    root = Path(recipe["runtime_root"])
    profile = root / "development-publisher.json"
    if hashlib.sha256(profile.read_bytes()).hexdigest() != state["publisher_profile_sha256"]:
        raise ValueError("publisher profile changed after acceptance")
    entries = json.loads(profile.read_text())
    if len(entries) != 1 or entries[0]["namespace"] != "local-development":
        raise ValueError("expected the exact local development publisher")
    public = bytes(entries[0]["public_key"])
    if len(public) != 32 or hashlib.sha256(public).hexdigest() != state["key_fingerprint"]:
        raise ValueError("publisher key fingerprint mismatch")
    core = Path(state["core_primary"])
    if not core.is_absolute() or not core.resolve().is_relative_to(root / "cores"):
        raise ValueError("core must belong to the isolated candidate cache")
    if rank == 0 and hashlib.sha256(core.read_bytes()).hexdigest() != state["core_primary_sha256"]:
        raise ValueError("exported primary changed after acceptance")
    verify_export_receipt(recipe, state)
    command = render(recipe, rank, str(core))["serve"]
    verify_native_arm(recipe, command)
    return command + ["--offline", "--dangerously-approve-key", state["key_fingerprint"],
                      "--dangerously-accept-publisher", "local-development"]


def finish_child(child, root, action, rank, invocation, stopping):
    """Reap the actual native process and retain its result across unit collection."""
    forced = False
    if child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=60)
        except subprocess.TimeoutExpired:
            forced = True
            child.kill()
            child.wait()
    result = {'schema': 1, 'event': 'native_exit', 'action': action, 'rank': rank,
              'invocation_id': invocation, 'native_pid': child.pid,
              'native_returncode': child.returncode, 'shutdown_requested': stopping,
              'forced_kill': forced, 'time': datetime.now(timezone.utc).isoformat()}
    path = root / 'local' / f'native-exit-{action}-rank{rank}-{invocation}.json'
    temporary = path.with_suffix('.json.tmp')
    with temporary.open('x') as output:
        output.write(json.dumps(result) + '\n')
        output.flush()
        os.fsync(output.fileno())
    temporary.replace(path)
    print(json.dumps(result), flush=True)
    code = child.returncode
    return code if code >= 0 else 128 - code


def stop_peer(ssh, unit, allow_drain):
    """Match upstream's head-first shutdown and 30-second natural peer drain.

    A successful head exit does not mean peer resource teardown has finished.
    Sending the worker SIGTERM immediately can kill it before its coordinated
    exit. Failed heads still request immediate peer cleanup.
    """
    if allow_drain:
        started = time.monotonic()
        deadline = started + 30
        outcome = 'deadline'
        while (remaining := deadline - time.monotonic()) > 0:
            try:
                peer = subprocess.run(ssh + ['systemctl', '--user', 'show', unit,
                                            '--property=ActiveState', '--value'],
                                      text=True, capture_output=True,
                                      timeout=min(5, remaining))
            except subprocess.TimeoutExpired:
                outcome = 'probe_timeout'
                break
            if peer.returncode != 0:
                outcome = 'probe_failed'
                break
            if peer.stdout.strip() in ('inactive', 'failed'):
                outcome = peer.stdout.strip()
                break
            time.sleep(min(1, max(0, deadline - time.monotonic())))
        print(json.dumps({'event': 'peer_drain', 'unit': unit, 'outcome': outcome,
                          'elapsed_s': time.monotonic() - started}), flush=True)
    # Still clean up on a timeout or failed peer; its real native exit remains
    # authoritative and a forced/signal exit cannot pass the graceful gate.
    subprocess.run(ssh + ['systemctl', '--user', 'stop', unit], timeout=65, check=False)


def prepare_launch(recipe, rank):
    plan = render(recipe, rank)
    argv = plan["prepare"]
    # The build unit installed the extras. Keep the complete ignition subcommand.
    offline = ["--offline"] if reviewed_stack(recipe) else []
    return (["uv", "run", *offline, "--no-sync", *argv[argv.index("ignition"):]],
            Path(plan["cwd"]), {**os.environ, **plan["prepare_env"]})


def overlay_module(source):
    """Module a patched overlay source is imported as; recipes and Ignition use FlashInfer's b12x alias."""
    name = source.removesuffix(".py").replace("/", ".")
    prefix = "flashinfer.experimental.b12x."
    return "b12x." + name.removeprefix(prefix) if name.startswith(prefix) else name


@contextmanager
def prepare_sources(recipe, project, env):
    """Overlay pinned recipes and FlashInfer patches for the export, including the peer and compiler children.
    Yields the export_receipt() keywords for what was applied."""
    root = Path(recipe["runtime_root"])
    patches = [(p, p["source"], "export_fixes_sha256") for p in export_fixes(recipe)]
    vision = vision_patch(recipe)
    if vision:
        patches.append((vision, VISION_SOURCE, "recipes_patch_sha256"))
    if not patches:
        yield {}
        return
    # verify_environment() pinned the editable FlashInfer and Ignition packages to these checkouts.
    stack = project.parent
    trees = {"hyperflare_recipes": project / "hyperflare_recipes",
             "flashinfer": stack / "flashinfer/flashinfer",
             "ignition": stack / "flare/ignition"}
    # Packages whose overlay path stays stable per pin and fix set, with the recipe key of their pin.
    stable = {"flashinfer": "flashinfer_revision", "ignition": "flare_revision"}
    top = lambda source: source.split("/", 1)[0]
    applied = {}
    with tempfile.TemporaryDirectory(prefix="glm53-recipes-") as directory, ExitStack() as cleanup:
        roots = {}
        for name in sorted({top(source) for _, source, _ in patches}):
            base = Path(directory)
            if name in stable:
                # Ignition keys FlashInfer's JIT workspace on this package's path, so keep the path
                # stable per pin and fix set: the T and V exports and later attempts share one workspace.
                ident = " ".join([recipe[stable[name]],
                                  *(p["sha256"] for p, source, _ in patches if top(source) == name)])
                base = root / "local/export-overlay" / f"{name}-{hashlib.sha256(ident.encode()).hexdigest()[:16]}"
                if base.exists():
                    shutil.rmtree(base)  # left by an export that was killed
                base.mkdir(parents=True)
                cleanup.callback(shutil.rmtree, base)
            roots[name] = base
            # FlashInfer's data/ entries are absolute links into the pinned checkout; keep them as links.
            shutil.copytree(trees[name], base / name, symlinks=True,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            if name == "ignition":
                # Without flare on PATH, ignition.cli.runtime.binary() looks in <checkout>/flare-cli;
                # the two-rank export's checkpoint fabric runs that binary.
                (base / "flare-cli").symlink_to(stack / "flare/flare-cli", target_is_directory=True)
        for patch, source, key in patches:
            overlay = roots[top(source)]
            target = overlay / source
            if sha256(target) != patch["source_sha256"]:
                raise ValueError(f"unexpected {source} before patch")
            payload = (root / patch["path"]).read_bytes()
            digest = hashlib.sha256(payload).hexdigest()
            if digest != patch["sha256"]:
                raise ValueError(f"{patch['path']} digest changed during preparation")
            subprocess.run(["git", "apply", "--whitespace=error", "-"], cwd=overlay,
                           input=payload, check=True)
            if sha256(target) != patch["patched_sha256"]:
                raise ValueError(f"unexpected {source} after patch")
            if key == "export_fixes_sha256":
                applied.setdefault(key, []).append(digest)
            else:
                applied[key] = digest
        paths = [str(base) for base in dict.fromkeys(roots.values())]
        env["PYTHONPATH"] = os.pathsep.join(filter(None, (*paths, env.get("PYTHONPATH"))))
        # A Python child launched in the unpatched project must not prepend its cwd.
        env["PYTHONSAFEPATH"] = "1"
        expected = {overlay_module(source): roots[top(source)] / source for _, source, _ in patches}
        # The b12x alias roots itself at the flashinfer package that import resolves first.
        expected = {**{name: roots[name] / name / "__init__.py" for name in stable if name in roots},
                    **expected}
        probe = subprocess.check_output(
            ["uv", "run", "--offline", "--no-sync", "python", "-c",
             "import sys; from importlib.util import find_spec; "
             "print('\\n'.join(find_spec(m).origin for m in sys.argv[1:]))", *expected],
            cwd=project, env=env, text=True,
        )
        if [Path(line).resolve() for line in probe.splitlines()] != [p.resolve() for p in expected.values()]:
            raise ValueError("ignition environment did not select the patched sources")
        print(json.dumps({**applied, "patched_sha256": {s: sha256(roots[top(s)] / s) for _, s, _ in patches}}),
              flush=True)
        yield applied


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "serve"))
    parser.add_argument("rank", type=int, choices=(0, 1))
    args = parser.parse_args()
    recipe = load_recipe(RECIPE)
    if args.action == "serve":
        recipe = serving_recipe(recipe)
    root = Path(recipe["runtime_root"])
    invocation = os.environ.get('INVOCATION_ID', uuid.uuid4().hex)
    if re.fullmatch(r'[0-9a-f]{32}', invocation) is None:
        raise ValueError('invalid service invocation ID')
    failures = blockers(recipe, inspect_host(recipe, args.rank, include_flare_owner=(args.action != "serve")))
    running = subprocess.check_output(["docker", "ps", "-q", "--filter", "name=^/vllm_node$"], text=True).strip()
    if failures or running:
        raise RuntimeError("candidate start refused: " + "; ".join(failures + (["incumbent container running"] if running else [])))
    subprocess.run(["sha256sum", "--check", str(root / "local/build.sha256")],
                   cwd=root / "upstream/flare", check=True)
    if args.action == "prepare":
        command, cwd, env = prepare_launch(recipe, args.rank)
        if reviewed_stack(recipe):
            served = serving_recipe(recipe)
            verify_native_arm(served, render(served, args.rank)["serve"])
            from flare_refresh_stack import verify_environment
            verify_environment(cwd, env)
        with prepare_sources(recipe, cwd, env) as applied:
            return supervise(args, recipe, command, cwd, env, invocation, applied)
    else:
        cwd, env = root / "upstream/flare", None
        check_prefix_cache_disk_headroom(recipe)
        state = json.loads((root / "local/accepted-core.json").read_text())
        command = serving_command(recipe, args.rank, state)
    return supervise(args, recipe, command, cwd, env, invocation, {})


def supervise(args, recipe, command, cwd, env, invocation, applied):
    root = Path(recipe["runtime_root"])
    print(json.dumps({"action": args.action, "rank": args.rank, "argv": command}), flush=True)
    unit = ("b12x-flare-prepare@1.service" if args.action == "prepare" else "b12x-flare@1.service")
    ssh = ["ssh", "-n", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "nvidia@" + recipe["worker_address"]]
    if args.rank == 0:
        subprocess.run(ssh + ["systemctl", "--user", "start", "--no-block", unit], check=True, timeout=20)
    child = None
    exit_code = None
    stopping = False
    export_log = None
    previous_primaries = set()
    if args.action == "prepare":
        if args.rank == 0:
            previous_primaries = {p.resolve() for p in (root / "cores/models").glob("**/model.safetensors")}
        log_path = root / "logs" / f"export-rank{args.rank}-{uuid.uuid4().hex}.log"
        export_log = log_path.open("x")
        print(f"Preparation output: {log_path}", flush=True)

    def stop(_signum, _frame):
        nonlocal stopping
        stopping = True
        if child is not None and child.poll() is None:
            child.terminate()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        output = {} if export_log is None else {"stdout": export_log, "stderr": subprocess.STDOUT}
        child = subprocess.Popen(command, cwd=cwd, env=env, **output)
        deadline = time.monotonic() + 900
        ready = False
        while not stopping and child.poll() is None:
            if args.rank == 0:
                try:
                    peer = subprocess.run(ssh + ["systemctl", "--user", "show", unit, "--property=ActiveState", "--value"],
                                          text=True, capture_output=True, timeout=20)
                except subprocess.TimeoutExpired:
                    if stopping:
                        break
                    raise
                # systemd sends SIGTERM to the whole control group. The peer
                # check can be interrupted while both ranks shut down normally.
                if stopping:
                    break
                if peer.returncode != 0 or peer.stdout.strip() in ("failed", "deactivating"):
                    raise RuntimeError("peer failed or became unreachable")
                if args.action == "serve":
                    if peer.stdout.strip() not in ("active", "activating"):
                        raise RuntimeError("serving peer exited")
                    if not ready:
                        ready = flare_healthy(recipe["api_port"], timeout=2)
                        if ready:
                            print("Candidate health HTTP 200, status ok; hardware qualification remains required", flush=True)
                        elif time.monotonic() > deadline:
                            raise RuntimeError("candidate readiness timed out")
            time.sleep(2)
        if args.action == "prepare" and args.rank == 0 and not stopping and child.returncode == 0:
            receipt = export_receipt(recipe, command, log_path, previous_primaries, **applied)
            receipt_path = root / "local" / (log_path.stem + ".json")
            receipt_path.write_text(json.dumps(receipt, indent=2) + "\n")
            print(f"Export provenance awaiting acceptance: {receipt_path}", flush=True)
    finally:
        try:
            if child is not None:
                exit_code = finish_child(child, root, args.action, args.rank, invocation, stopping)
        finally:
            try:
                if args.rank == 0:
                    stop_peer(ssh, unit, args.action == 'serve' and stopping and exit_code == 0)
            finally:
                if export_log is not None:
                    export_log.close()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
