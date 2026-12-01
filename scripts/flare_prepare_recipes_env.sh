#!/usr/bin/env bash
# Build isolated hyperflare-recipes preparation venv on an idle Spark (MemFree >= 90 GiB).
# Leaves /home/nvidia/b12x-flare/upstream/flare (5a4e8679) completely untouched for rollback.
set -euo pipefail
ROOT=/home/nvidia/b12x-flare
RECIPES_BUNDLE=${1:-"$ROOT/local/hyperflare-recipes-339ca580.bundle"}
FLARE_BUNDLE=${2:-"$ROOT/local/flare-571a4471.bundle"}
FLASHINFER_BUNDLE=${3:-"$ROOT/local/flashinfer-e34540cc7.bundle"}
RECIPES_REV=339ca580a3447e6c2d75afc163c3efe4491c64dc
FLARE_REV=571a44712a281dd2b523585ad57a8811405d063d
FLASHINFER_REV=e34540cc795c7a0be67943e9db1bf0518ec459ae

awk '/MemFree:/ {f=$2} /MemAvailable:/ {a=$2} END {exit !(f>=94371840 && a>=104857600)}' /proc/meminfo \
    || { echo "[b12x] Refusing venv build: MemFree < 90 GiB or MemAvailable < 100 GiB" >&2; exit 1; }

source "$ROOT/scripts/flare_env.sh"
BASE="$ROOT/upstream/s5-stack"
mkdir -p "$BASE"

clone_pin() {
    local bundle=$1 dest=$2 rev=$3
    if [[ ! -d "$dest/.git" ]]; then
        git clone --no-checkout "$bundle" "$dest"
    fi
    git -C "$dest" checkout --force --detach "$rev"
    [[ "$(git -C "$dest" rev-parse HEAD)" == "$rev" ]]
}

clone_pin "$FLARE_BUNDLE" "$BASE/flare" "$FLARE_REV"
clone_pin "$FLASHINFER_BUNDLE" "$BASE/flashinfer" "$FLASHINFER_REV"
clone_pin "$RECIPES_BUNDLE" "$BASE/hyperflare-recipes" "$RECIPES_REV"

# Point uv sources at the exact pinned local clones so zero branch drift can occur.
/home/nvidia/.local/bin/uv run --offline --no-project --python /usr/bin/python3 python - "$BASE" <<'PY'
from pathlib import Path
import sys

base = Path(sys.argv[1])
pyproj = base / "hyperflare-recipes/pyproject.toml"
text = pyproj.read_text()
text = text.replace(
    'ignition = { git = "https://github.com/NVIDIA/hyperflare-inference.git", branch = "main" }',
    f'ignition = {{ path = "{base / "flare"}", editable = true }}\n'
    f'flare-heliopause = {{ path = "{base / "flare/heliopause"}" }}',
)
text = text.replace(
    'flashinfer-python = { git = "https://github.com/local-inference-lab/flashinfer.git", branch = "main" }',
    f'flashinfer-python = {{ path = "{base / "flashinfer"}", editable = true }}',
)
pyproj.write_text(text)

# Also align ignition's pyproject.toml flare-heliopause & flashinfer sources to local clones.
ign_pyproj = base / "flare/pyproject.toml"
ign_text = ign_pyproj.read_text()
ign_text = ign_text.replace(
    'flashinfer-python = { git = "https://github.com/local-inference-lab/flashinfer.git", branch = "main" }',
    f'flashinfer-python = {{ path = "{base / "flashinfer"}", editable = true }}',
)
ign_pyproj.write_text(ign_text)
PY

# Use exact Python 3.12.14 already present in uv cache.
PYBIN=/home/nvidia/.local/share/uv/python/cpython-3.12.14-linux-aarch64-gnu/bin/python3
cd "$BASE/hyperflare-recipes"
uv sync --python "$PYBIN" --extra test --no-build-isolation-package flashinfer-python 2>&1 || \
    uv sync --python "$PYBIN" --extra test

# Verify core imports and versions.
"$BASE/hyperflare-recipes/.venv/bin/python" -c "
import torch, flashinfer, b12x, ignition, hyperflare_recipes, flare_heliopause
print('OK:', torch.__version__, 'cuda:', torch.version.cuda, 'b12x:', b12x.__file__)
"
echo "=== §5 preparation venv ready at $BASE/hyperflare-recipes ==="
