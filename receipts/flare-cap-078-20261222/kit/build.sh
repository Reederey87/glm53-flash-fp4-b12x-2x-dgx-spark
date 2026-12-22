# Usage: bash build.sh   (head; called by run.sh with production stopped under the cap-078-build marker)
# Builds Flare v0.7.8 with the ported cap patch once (offline: prefetch.sh cached the crates), publishes the immutable arm on both
# ranks, and checks it there against V's signed vision core (CPU only).
source "$(dirname "$0")/common.sh"
[[ $(cat "$marker") == cap-078-build ]]
kit=$(cat "$e/kit-commit")
[[ $kit =~ ^[0-9a-f]{40}$ && -s $e/parse-argv && -d $e/prefetch && ! -e $e/stock ]]
(cd "$e" && sha256sum --quiet -c SHA256SUMS)
out=$e/build
mkdir "$out"
source scripts/flare_env.sh
export CARGO_NET_OFFLINE=true
check_mem='grep -E "^Mem(Free|Available):" /proc/meminfo'
py "$e/release.py" > "$out/release0.json"
peer "~/.local/bin/uv run --offline --no-project --python /usr/bin/python3 python $e/release.py" > "$out/release1.json"
py scripts/flare_production.py wait-memory --deadline 600
{ bash -ec "$check_mem"; peer "$check_mem"; } | tee "$out/idle" | awk '/^MemFree:/ && $2>=94371840 {f++} /^MemAvailable:/ && $2>=104857600 {a++} END{exit !(a==2 && f==2)}'
lab="$PWD/$e/stock"
echo "$(date -u +%FT%TZ) building $trev"
flock -n local/gpu-operation.lock /bin/bash "$e/flare_build_binary_arm.sh" "$e/flare.bundle" "$trev" "$kit" "$lab" "$tpatch" > "$out/stock.log" 2>&1
test -s "$lab/inspect.txt"
grep -E 'test result:|^\{"arm":' "$out/stock.log"
arm=$(tarm)
[[ $arm =~ ^[a-f0-9]{64}$ && $arm != "$varm" ]]
(cd native && sha256sum "$arm/manifest.json" "$arm/flare") > "$e/stock.digest"
[[ $(jq -er .binary_sha256 "native/$arm/manifest.json") == "$(tail -1 "$e/stock.digest" | cut -d' ' -f1)" ]]
jq -e --arg r "$trev" --arg k "$kit" --arg p "$tpatch" --arg s "$(sha256sum < "$tpatch" | cut -c1-64)" \
 '.kind=="upstream-binary-refresh" and .flare_binary_revision==$r and .kit_commit==$k
 and .patch_path==$p and .patch_sha256==$s and .supports_mixed_prefill_cap==true' "native/$arm/manifest.json" > /dev/null
# The worker has no arm or artifact of its own yet; the published bytes are checked there before use.
peer "test ! -e native/$arm && test ! -e $e/$arm && test ! -e $e/stock && test ! -e $e/artifact.json && test ! -e $e/stock.digest && mkdir $e/$arm"
pscp "$e/$arm/" "native/$arm/manifest.json" "native/$arm/flare"
pscp "$e/" "$e/stock.digest" "$lab/artifact.json"
art=$(sha256sum < "$lab/artifact.json" | cut -c1-64)
peer "cd $e && sha256sum --quiet -c stock.digest && test \"\$(sha256sum < artifact.json | cut -c1-64)\" = $art && mkdir stock && mv -n artifact.json stock/artifact.json && test ! -e artifact.json && mv -Tn $arm ../../native/$arm && test ! -e $arm && cd ../../native && sha256sum --quiet -c ../$e/stock.digest"
[[ $(peer "jq -er .arm $e/stock/artifact.json") == "$arm" ]]
bash "$e/inspect.sh" 0
peer "bash $e/inspect.sh 1"
date -u +%FT%TZ > "$out/built"
echo "T arm $arm built and verified on both ranks"
