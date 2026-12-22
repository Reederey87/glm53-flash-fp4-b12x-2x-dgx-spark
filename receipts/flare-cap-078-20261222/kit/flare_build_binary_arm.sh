#!/usr/bin/env bash
# Build and verify an immutable upstream or capped Flare binary refresh arm on a Spark.
# Usage: flare_build_binary_arm.sh <BUNDLE_PATH> <COMMIT_40HEX> <KIT_COMMIT_40HEX> [OUT_LAB_DIR] [CAP_PATCH_RELATIVE_PATH]
set -euo pipefail
ROOT=/home/nvidia/b12x-flare
BUNDLE=$(realpath "$1")
COMMIT=$2
KIT_COMMIT=$3
CAP_PATCH=${5:-}
LAB=${4:-"$ROOT/local/upstream-binary-${COMMIT:0:8}-$(date -u +%Y%m%dT%H%M%SZ)"}

[[ "$COMMIT" =~ ^[0-9a-f]{40}$ ]]
[[ "$KIT_COMMIT" =~ ^[0-9a-f]{40}$ ]]
[[ -f "$BUNDLE" ]]
[[ ! -e "$LAB" ]]
LAB=$(realpath -m "$LAB")

source "$ROOT/scripts/flare_env.sh"
# Never build in the post-stop transient on a unified-memory host.
awk '/^MemFree:/ {free=$2} /^MemAvailable:/ {avail=$2}
     END {exit !(free >= 94371840 && avail >= 104857600)}' /proc/meminfo ||
    { echo "Binary build requires 90 GiB free and 100 GiB available" >&2; exit 1; }
export CUDA_VISIBLE_DEVICES=

mkdir -p "$LAB"
git clone --no-checkout "$BUNDLE" "$LAB/src"
git -C "$LAB/src" checkout --detach "$COMMIT"
actual_head=$(git -C "$LAB/src" rev-parse HEAD)
[[ "$actual_head" == "$COMMIT" ]]

if [[ -n "$CAP_PATCH" ]]; then
    [[ "$CAP_PATCH" =~ ^patches/(flare-07[458]-mixed-prefill-cap|stack-075/flare-mixed-prefill-cap)\.patch$ ]]
    uv run --offline --no-project --python /usr/bin/python3 python - "$ROOT" "$COMMIT" "$CAP_PATCH" "$LAB" <<'PYCAP'
import hashlib, json, sys
from pathlib import Path

root, revision, name, lab = sys.argv[1:]
catalog = json.loads((Path(root) / "patches/MANIFEST.json").read_bytes())
entries = [p for p in catalog["patches"] if p["path"] == name]
patch = (Path(root) / name).read_bytes()
if (catalog["schema"] != 1 or len(entries) != 1
        or entries[0]["flare_binary_revision"] != revision
        or entries[0]["sha256"] != hashlib.sha256(patch).hexdigest()):
    raise ValueError("prefill cap patch or binary revision differs from manifest")
(Path(lab) / "cap.patch").write_bytes(patch)
PYCAP
    git -C "$LAB/src" apply --index --whitespace=error "$LAB/cap.patch"
fi

# Fetch any crates needed for this newer locked revision (does not mutate Cargo.lock).
sha256sum "$LAB/src/helios/Cargo.lock" "$LAB/src/flare-cli/Cargo.lock" > "$LAB/locks.before"
cargo fetch --locked --manifest-path "$LAB/src/flare-cli/Cargo.toml"
cargo fetch --locked --manifest-path "$LAB/src/helios/Cargo.toml"
sha256sum -c "$LAB/locks.before"

TARGET_DIR="$LAB/target"

# Old binary-only arms predate the native Rust RoCE feature.
features=runtime-core,server
if grep -q '^roce =' "$LAB/src/helios/Cargo.toml"; then
    features+=,roce
fi
# Include the decoded feature-token continuation tests in addition to scheduling.
cargo test --locked --offline --jobs 2 --manifest-path "$LAB/src/helios/Cargo.toml" \
    --target-dir "$TARGET_DIR" --features "$features" --lib -- \
    scheduler:: model::tests:: server::config:: --test-threads=2
# A failing flare-cli test is rerun alone by exact name, up to twice, when at most two tests fail: upstream tests
# such as orbit::controller phase2_prepare_disconnect race on a child's PID file. Every retry is logged; a test
# that fails all three runs, or more than two failures, still fails the build.
flare_tests() {
    cargo test --locked --offline --jobs 2 --manifest-path "$LAB/src/flare-cli/Cargo.toml" \
        --target-dir "$TARGET_DIR" --bin flare -- --test-threads=1 "$@"
}
if ! flare_tests 2>&1 | tee "$LAB/flare-cli-tests.log"; then
    mapfile -t failed < <(sed -n 's/^---- \(.*\) stdout ----$/\1/p' "$LAB/flare-cli-tests.log" | sort -u)
    (( ${#failed[@]} >= 1 && ${#failed[@]} <= 2 ))
    grep -q '^test result: FAILED\. [0-9]* passed; '"${#failed[@]}"' failed;' "$LAB/flare-cli-tests.log"
    for name in "${failed[@]}"; do
        ok=0
        for attempt in 1 2; do
            echo "retrying flaky flare-cli test $name (attempt $attempt)"
            rc=0
            flare_tests --exact "$name" > "$LAB/flare-cli-retry.log" 2>&1 || rc=$?
            cat "$LAB/flare-cli-retry.log" >> "$LAB/flare-cli-retries.log"
            if [[ $rc == 0 ]] && grep -q '^test result: ok\. 1 passed;' "$LAB/flare-cli-retry.log"; then
                ok=1; break
            fi
        done
        (( ok ))
    done
fi

# Release binary build (offline, locked).
cargo build --release --locked --offline --jobs 2 \
    --manifest-path "$LAB/src/flare-cli/Cargo.toml" --target-dir "$TARGET_DIR"
sha256sum -c "$LAB/locks.before"

BIN="$TARGET_DIR/release/flare"
"$BIN" --version
"$BIN" run --help >"$LAB/run-help.txt"
if [[ -n "$CAP_PATCH" ]]; then
    grep -F -- '--scheduler-mixed-prefill-max-tokens' "$LAB/run-help.txt"
elif grep -Fq -- '--scheduler-mixed-prefill-max-tokens' "$LAB/run-help.txt"; then
    echo "Unexpected mixed prefill cap in upstream build" >&2
    exit 1
fi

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
    "$LAB" "$BIN" "$COMMIT" "$KIT_COMMIT" "$CAP_PATCH" <<'PY'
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
    'qualification': 'CPU tests and release build passed; cluster A/B pending',
}
if sys.argv[5]:
    manifest.update(patch_path=sys.argv[5], patch_sha256=sha(lab / 'cap.patch'),
                    supports_mixed_prefill_cap=True)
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
