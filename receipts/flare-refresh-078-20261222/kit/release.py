"""Unprivileged page-cache release before a memory gate: sync, then POSIX_FADV_DONTNEED on large read-only inputs.
Advisory only; never deletes data. Prints the MemFree change."""
import json, os
from pathlib import Path

root = Path("/home/nvidia/b12x-flare")
recipe = json.loads((root / "recipes/flare-glm53.json").read_bytes())
snapshot = Path(recipe["hub_cache"]) / "models--nvidia--GLM-5.3-Flash-FP4-Local/snapshots" / recipe["checkpoint_revision"]


def memfree():
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemFree:"):
            return int(line.split()[1])


def files():
    for p in snapshot.iterdir():
        if p.resolve().is_file():
            yield p.resolve()
    for base in (root / "cores", root / "kernels", root / "staging", root / "local/refresh-078-20261222/prefetch", root / "local/refresh-078-20261222/stock",
                 root / "local/vision-075-20261217/capped", root / "local/vision-075-20261217/bundles",
                 root / "native", Path.home() / ".cargo/registry", Path.home() / ".cargo/git", Path.home() / ".cache/uv", root / "logs"):
        if base.is_dir():
            for p in base.rglob("*"):
                if p.is_file() and not p.is_symlink():
                    yield p


before = memfree()
os.sync()
count = 0
bundle = root / "local/refresh-078-20261222/flare.bundle"
for path in set(files()) | ({bundle} if bundle.is_file() else set()):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        continue
    try:
        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        count += 1
    except OSError:
        pass
    finally:
        os.close(fd)
print(json.dumps({"files": count, "memfree_kib_before": before, "memfree_kib_after": memfree()}))
