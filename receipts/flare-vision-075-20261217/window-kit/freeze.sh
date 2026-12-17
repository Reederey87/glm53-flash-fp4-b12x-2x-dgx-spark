# Mac-side: bash freeze.sh KIT_COMMIT   (from the window directory). Populates kit/ from the kit commit and rewrites SHA256SUMS.
set -euo pipefail
cd "$(dirname "$0")"
kit=$1
[[ $kit =~ ^[0-9a-f]{40}$ ]]
repo=../..
eval "$(grep '^kit_files=' common.sh)"
[[ ! -e kit.new ]]
for f in $kit_files; do
 mkdir -p "kit.new/$(dirname "$f")"
 git -C "$repo" show "$kit:$f" > "kit.new/$f"
done
rm -rf kit
mv kit.new kit
echo "$kit" > kit-commit
files="accept.py build.sh check.sh common.sh exitcheck.sh export.sh fixtests.sh flare_build_binary_arm.sh inspect.sh preflight.sh"
files="$files recipe.py release.py restore.sh run.sh stage.sh start.sh stop.sh verify.py upstream-tests/test_roce_proxy_parity.py"
files="$files flags locks.sha256 tracked.sha256 gate.txt kit-commit"
# Every operator script is listed; an unlisted one would not be frozen.
present=$(ls *.sh *.py | grep -vx freeze.sh | sort)
listed=$(echo $files | tr ' ' '\n' | grep -E '^[^/]+\.(sh|py)$' | sort)
[[ "$present" == "$listed" ]]
files="$files bundles/flare.bundle bundles/flashinfer.bundle bundles/hyperflare-recipes.bundle"
for f in $kit_files; do files="$files kit/$f"; done
for f in $files; do [[ -f $f ]]; done
shasum -a 256 $files > SHA256SUMS.tmp
mv SHA256SUMS.tmp SHA256SUMS
wc -l < SHA256SUMS
