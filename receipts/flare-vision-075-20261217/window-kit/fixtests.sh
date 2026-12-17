# Usage: bash fixtests.sh   (rank 0, from stage.sh; owner stopped, kit staged)
# Upstream CPU regression tests for the one v0.7.5 overlay fix (open Flare #954 at 49dbda62) against the pinned
# Ignition plus the kit patch, applied exactly as the export overlay applies it. upstream-tests/ holds a0df39ba's
# tests/preparation/test_roce_proxy_parity.py with the PR's own test hunk applied. Fails the stage step before any export.
source "$(dirname "$0")/common.sh"
stack="$PWD/$stack_dir"
t=$(mktemp -d /tmp/glm53-fixtests-XXXXXX)
trap 'rm -rf "$t"' EXIT
mkdir -p "$t/flare-tests"
cp -a "$stack/flare/ignition" "$t/"
find "$t" -name __pycache__ -prune -exec rm -rf {} +
jq -r '.patches[]|select(.status=="export-fix" and .flare_revision=="'"${pin[flare]}"'")|"\(.path) \(.source) \(.source_sha256) \(.patched_sha256) \(.sha256)"' \
 patches/MANIFEST.json > "$t/fixes"
[[ $(wc -l < "$t/fixes") == 1 ]]
while read -r p s a b h; do
 echo "$h  $p" | sha256sum --quiet -c
 echo "$a  $t/$s" | sha256sum --quiet -c
 (cd "$t" && git apply --whitespace=error -) < "$p"
 echo "$b  $t/$s" | sha256sum --quiet -c
done < "$t/fixes"
cp -p "$d"/upstream-tests/test_roce_proxy_parity.py "$t/flare-tests/"
run() { (cd "$t" && CUDA_VISIBLE_DEVICES= PYTHONPATH="$t" PYTHONSAFEPATH=1 timeout 1200 ~/.local/bin/uv run --project "$stack/hyperflare-recipes" --offline --no-sync python "$@"); }
origin=$(run -c 'import ignition.components.roce._preparation as m; print(m.__file__)')
[[ $origin == "$t/ignition/components/roce/_preparation.py" ]]
# The PR's two tests; the file's other cases need the full Flare checkout and are deselected as upstream ran them.
run -m pytest -q -p no:cacheprovider --confcutdir=flare-tests flare-tests/test_roce_proxy_parity.py \
 -k "b12x_dependencies or load_programs"
echo "upstream #954 CPU regression tests passed on the patched pin (CUDA hidden)"
