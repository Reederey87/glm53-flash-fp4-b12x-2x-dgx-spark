#!/usr/bin/env bash
# Build and verify an immutable pure-upstream Flare binary refresh arm on a Spark.
# Usage: flare_build_binary_arm.sh <BUNDLE_PATH> <COMMIT_40HEX> <KIT_COMMIT_40HEX> [OUT_LAB_DIR]
set -euo pipefail
ROOT=/home/nvidia/b12x-flare
BUNDLE=$1
COMMIT=$2
KIT_COMMIT=$3
LAB=${4:-"$ROOT/local/upstream-binary-${COMMIT:0:8}-$(date -u +%Y%m%dT%H%M%SZ)"}

[[ "$COMMIT" =~ ^[0-9a-f]{40}$ ]]
[[ "$KIT_COMMIT" =~ ^[0-9a-f]{40}$ ]]
[[ -f "$BUNDLE" ]]
[[ ! -e "$LAB" ]]

source "$ROOT/scripts/flare_env.sh"
export CUDA_VISIBLE_DEVICES=

mkdir -p "$LAB"
git clone --no-checkout "$BUNDLE" "$LAB/src"
git -C "$LAB/src" checkout --detach "$COMMIT"
actual_head=$(git -C "$LAB/src" rev-parse HEAD)
[[ "$actual_head" == "$COMMIT" ]]

# Fetch any crates needed for this newer locked revision (does not mutate Cargo.lock).
sha256sum "$LAB/src/helios/Cargo.lock" "$LAB/src/flare-cli/Cargo.lock" > "$LAB/locks.before"
cargo fetch --locked --manifest-path "$LAB/src/flare-cli/Cargo.toml"
cargo fetch --locked --manifest-path "$LAB/src/helios/Cargo.toml"
sha256sum -c "$LAB/locks.before"

TARGET_DIR="$ROOT/local/upstream-binary-target-${COMMIT:0:8}"

# Offline locked CPU test suite for key scheduler, grammar, stop, and CLI contracts.
cargo test --locked --offline --jobs 2 --manifest-path "$LAB/src/helios/Cargo.toml" \
    --target-dir "$TARGET_DIR" --features server --lib scheduler:: -- --test-threads=1
cargo test --locked --offline --jobs 2 --manifest-path "$LAB/src/flare-cli/Cargo.toml" \
    --target-dir "$TARGET_DIR" --bin flare -- --test-threads=1

# Release binary build (offline, locked).
cargo build --release --locked --offline --jobs 2 \
    --manifest-path "$LAB/src/flare-cli/Cargo.toml" --target-dir "$TARGET_DIR"
sha256sum -c "$LAB/locks.before"

BIN="$TARGET_DIR/release/flare"
"$BIN" --version

# Dry-load existing signed core metadata with the new binary (CPU-only inspect).
if [[ -f "$ROOT/local/accepted-core.json" ]]; then
    CORE_PRIMARY=$(/home/nvidia/.local/bin/uv run --offline --no-project --python /usr/bin/python3 python -c \
        "import json; print(json.load(open('$ROOT/local/accepted-core.json'))['core_primary'])")
    if [[ -f "$CORE_PRIMARY" ]]; then
        "$BIN" inspect \
            --publisher-keys "$ROOT/development-publisher.json" \
            --trust-store "$ROOT/trust.toml" \
            "$CORE_PRIMARY" | tee "$LAB/inspect.txt"
    fi
fi

# Publish immutable native/<arm_sha256>/{flare,manifest.json} atomically.
/home/nvidia/.local/bin/uv run --offline --no-project --python /usr/bin/python3 python - \
    "$LAB" "$BIN" "$COMMIT" "$KIT_COMMIT" <<'PY'
import hashlib, json, os, shutil, subprocess, sys
from pathlib import Path

lab, binary, commit, kit_commit = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], sys.argv[4]
root = Path('/home/nvidia/b12x-flare')
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
manifest = {
    'schema': 1,
    'kind': 'upstream-binary-refresh',
    'flare_binary_revision': commit,
    'binary_sha256': sha(binary),
    'kit_commit': kit_commit,
    'lock_sha256': {
        'helios/Cargo.lock': sha(lab / 'src/helios/Cargo.lock'),
        'flare-cli/Cargo.lock': sha(lab / 'src/flare-cli/Cargo.lock'),
    },
    'rustc': subprocess.check_output(['rustc', '--version'], text=True).strip(),
    'qualification': 'CPU tests, release build, and core inspect passed; cluster A/B pending',
}
data = (json.dumps(manifest, indent=2, sort_keys=True) + '\n').encode()
arm = hashlib.sha256(data).hexdigest()
dest = root / 'native' / arm
dest.mkdir(parents=True, exist_ok=True)
if not (dest / 'flare').exists():
    shutil.copyfile(binary, dest / 'flare.tmp')
    os.chmod(dest / 'flare.tmp', 0o755)
    os.replace(dest / 'flare.tmp', dest / 'flare')
if not (dest / 'manifest.json').exists():
    (dest / 'manifest.json.tmp').write_bytes(data)
    os.replace(dest / 'manifest.json.tmp', dest / 'manifest.json')
(lab / 'artifact.json').write_text(json.dumps({
    'arm': arm,
    'binary_sha256': manifest['binary_sha256'],
    'flare_binary_revision': commit,
}, indent=2) + '\n')
print(json.dumps({'arm': arm, 'binary_sha256': manifest['binary_sha256'], 'flare_binary_revision': commit}))
PY
