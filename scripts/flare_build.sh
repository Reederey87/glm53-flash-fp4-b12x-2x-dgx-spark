#!/usr/bin/env bash
# Run only through b12x-flare-build@.service, after the two-node window gate.
set -euo pipefail
ROOT=/home/nvidia/b12x-flare
rank="${1:?rank required}"
[[ "$rank" == 0 || "$rank" == 1 ]]
[[ "$(id -un)" == nvidia && "$(uname -m)" == aarch64 ]]
source "$ROOT/scripts/flare_env.sh"
exec 9>"$ROOT/local/gpu-operation.lock"
flock -n 9
[[ -z "$(docker ps -q --filter name='^/vllm_node$')" ]] || { echo 'Incumbent container is running' >&2; exit 1; }
uv run --offline --no-project --python /usr/bin/python3 "$ROOT/scripts/flare_candidate.py" preflight --rank "$rank"
# Run uv in the export project and Cargo against the matching engine tree.
uv run --offline --no-project --python /usr/bin/python3 - "$ROOT" "$rank" <<'PYBUILD'
import os
from pathlib import Path
import subprocess
import sys

root, rank = Path(sys.argv[1]), int(sys.argv[2])
sys.path.insert(0, str(root / "scripts"))
from flare_candidate import CARGO_LOCKS, RECIPE, load_recipe, render, stack_directory

recipe = load_recipe(RECIPE)
plan = render(recipe, rank)
project = Path(plan["cwd"])
source = stack_directory(recipe) / "flare"
sync, cargo = plan["build"]
subprocess.run(sync + ["--python", "/home/nvidia/.local/share/uv/python/cpython-3.12.14-linux-aarch64-gnu/bin/python3"],
               cwd=project, check=True)
subprocess.run(cargo, cwd=source, check=True)
binary = source / "flare-cli/target/release/flare"
with (root / "local/flare-help.txt").open("w") as out:
    subprocess.run([binary, "--help"], stdout=out, check=True)
with (root / "local/cuda-probe.json").open("w") as out:
    subprocess.run(["uv", "run", "--no-sync", "python", root / "scripts/flare_cuda_probe.py"],
                   cwd=project, stdout=out, check=True)
files = [binary, project / "uv.lock", *(source / name for name in CARGO_LOCKS)]
target = root / "local/build.sha256"
with target.with_suffix(".tmp").open("w") as out:
    subprocess.run(["sha256sum", *files], stdout=out, check=True)
os.replace(target.with_suffix(".tmp"), target)
PYBUILD
printf 'Build and CUDA probe passed for rank %s\n' "$rank"
