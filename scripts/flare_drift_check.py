"""Read-only drift checker comparing tracked kit files against deployed Spark runtimes.

Never mutates host or cluster state. Exits 0 when head and worker match local git
bytes for every tracked runtime artifact, and 1 when drift or missing files exist.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

TRACKED_RUNTIME_FILES = (
    "recipes/flare-glm53.json",
    "scripts/flare_alerts.py",
    "scripts/flare_arrival_bench.py",
    "scripts/flare_candidate.py",
    "scripts/flare_config.py",
    "scripts/flare_production.py",
    "scripts/flare_production.sh",
    "scripts/flare_provenance.py",
    "scripts/flare_run.py",
    "scripts/flare_run.sh",
    "scripts/flare_smoke.py",
    "scripts/flare_watchdog.py",
)


def sha256_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def local_digests(repo_root: Path, relpaths=TRACKED_RUNTIME_FILES) -> dict[str, str | None]:
    return {rel: sha256_file(repo_root / rel) for rel in relpaths}


def parse_sha256sum_output(text: str, runtime_root: str) -> dict[str, str]:
    prefix = runtime_root.rstrip("/") + "/"
    digests = {}
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        digest, path = parts[0], parts[1].lstrip("*")
        if path.startswith(prefix):
            rel = path[len(prefix):]
        else:
            rel = path
        digests[rel] = digest
    return digests


def remote_digests(ssh_prefix: list[str], runtime_root: str, relpaths=TRACKED_RUNTIME_FILES) -> dict[str, str | None]:
    paths = [f"{runtime_root.rstrip('/')}/{rel}" for rel in relpaths]
    cmd = ssh_prefix + ["sha256sum " + " ".join(paths) + " 2>/dev/null || true"]
    out = subprocess.check_output(cmd, text=True, timeout=30)
    found = parse_sha256sum_output(out, runtime_root)
    return {rel: found.get(rel) for rel in relpaths}


def compare_digests(local: dict[str, str | None], hosts: dict[str, dict[str, str | None]]) -> dict:
    drifted = []
    missing = []
    matched = []
    for rel, expected in sorted(local.items()):
        row = {"file": rel, "local": expected, "hosts": {}}
        all_ok = expected is not None
        any_missing = expected is None
        for host, hmap in sorted(hosts.items()):
            actual = hmap.get(rel)
            row["hosts"][host] = actual
            if actual is None:
                any_missing = True
                all_ok = False
            elif actual != expected:
                all_ok = False
        if all_ok:
            matched.append(rel)
        elif any_missing:
            missing.append(row)
        else:
            drifted.append(row)
    return {
        "in_sync": not drifted and not missing,
        "matched_count": len(matched),
        "drifted": drifted,
        "missing": missing,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--runtime-root", default="/home/nvidia/b12x-flare")
    parser.add_argument("--head", default="nvidia@spark-a183.local")
    parser.add_argument("--worker-via-head", default="nvidia@192.168.177.11")
    args = parser.parse_args(argv)

    local = local_digests(args.repo)
    head_ssh = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", args.head]
    worker_ssh = head_ssh + ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", args.worker_via_head]
    hosts = {
        "head": remote_digests(head_ssh, args.runtime_root),
        "worker": remote_digests(worker_ssh, args.runtime_root),
    }
    report = compare_digests(local, hosts)
    print(json.dumps(report, indent=2))
    return 0 if report["in_sync"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
