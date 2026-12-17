# Usage: bash build.sh   (head; called by run.sh with production stopped and the kit staged on both ranks)
# Builds the a0df39ba + cap serving arm once, publishes it on both ranks, verifies it there, and installs it
# as the checkpoint-transport binary of both stack-075 checkouts.
source "$(dirname "$0")/common.sh"
[[ $(cat "$marker") == "$label" ]]
kit=$(cat "$d/kit-commit")
[[ $kit =~ ^[0-9a-f]{40}$ ]]
out=$d/build
mkdir "$out"
cmp "$cap_patch" "$d/kit/$cap_patch"
peer "cmp $cap_patch $d/kit/$cap_patch"
source scripts/flare_env.sh
export CARGO_NET_OFFLINE=true
check_mem='grep -E "^Mem(Free|Available):" /proc/meminfo'
py "$d/release.py" > "$out/release0.json"
peer "~/.local/bin/uv run --offline --no-project --python /usr/bin/python3 python $d/release.py" > "$out/release1.json"
py scripts/flare_production.py wait-memory --deadline 600
{ bash -ec "$check_mem"; peer "$check_mem"; } | tee "$out/idle" | awk '/^MemFree:/ && $2>=94371840 {f++} /^MemAvailable:/ && $2>=104857600 {a++} END{exit !(a==2 && f==2)}'
lab="$PWD/$d/capped"
echo "$(date -u +%FT%TZ) building $rev"
flock -n local/gpu-operation.lock /bin/bash "$d/flare_build_binary_arm.sh" "$d/bundles/flare.bundle" "$rev" "$kit" "$lab" "$cap_patch" > "$out/capped.log" 2>&1
test -s "$lab/inspect.txt"
grep -E 'test result:|^\{"arm":' "$out/capped.log"
(cd "$lab/src" && sha256sum -c "$PWD/../../locks.sha256")
arm=$(varm)
[[ $arm =~ ^[a-f0-9]{64}$ && $arm != "$control" ]]
(cd native && sha256sum "$arm/manifest.json" "$arm/flare") > "$d/capped.digest"
[[ $(cut -d' ' -f1 "$d/capped.digest" | head -1) == "$arm" ]]
[[ $(jq -er .binary_sha256 "native/$arm/manifest.json") == "$(tail -1 "$d/capped.digest" | cut -d' ' -f1)" ]]
jq -e --arg r "$rev" --arg k "$kit" --arg p "$cap_patch" --arg s "$cap_sha" \
 '.flare_binary_revision==$r and .kit_commit==$k and .patch_path==$p and .patch_sha256==$s and .supports_mixed_prefill_cap==true' \
 "native/$arm/manifest.json" > /dev/null
# The worker has no arm, artifact or digest of its own yet; the published bytes are checked there before use.
peer "test ! -e native/$arm && test ! -e $d/$arm && test ! -e $d/capped && test ! -e $d/artifact.json && test ! -e $d/capped.digest && mkdir $d/$arm"
scp -q "native/$arm/manifest.json" "native/$arm/flare" nvidia@192.168.177.11:"$PWD/$d/$arm/"
scp -q "$d/capped.digest" "$lab/artifact.json" nvidia@192.168.177.11:"$PWD/$d/"
art=$(sha256sum < "$lab/artifact.json" | cut -c1-64)
peer "cd $d && sha256sum --quiet -c capped.digest && test \"\$(sha256sum < artifact.json | cut -c1-64)\" = $art && mkdir capped && mv -n artifact.json capped/artifact.json && test ! -e artifact.json && mv -Tn $arm ../../native/$arm && test ! -e $arm && cd ../../native && sha256sum --quiet -c ../$d/capped.digest"
[[ $(peer "jq -er .arm $d/capped/artifact.json") == "$arm" ]]
bash "$d/inspect.sh" 0
peer "bash $d/inspect.sh 1"
# Ignition's checkpoint transport runs flare-cli/target/release/flare (git-ignored) from the stack checkout.
for r in 0 1; do
 cmd="install -D -m 755 native/$arm/flare $stack_dir/flare/flare-cli/target/release/flare.stage-\$\$ && mv -fT $stack_dir/flare/flare-cli/target/release/flare.stage-\$\$ $stack_dir/flare/flare-cli/target/release/flare && test \"\$(sha256sum < $stack_dir/flare/flare-cli/target/release/flare | cut -c1-64)\" = \"\$(jq -er .binary_sha256 native/$arm/manifest.json)\""
 # Ignition resolves the transport binary as shutil.which("flare") first: resolve it the way the export does
 # (flare_env.sh PATH, the stack's uv environment, the pinned Ignition) and require the verified bytes.
 probe="source scripts/flare_env.sh && cd $stack_dir/hyperflare-recipes && b=\$(PYTHONPATH=../flare PYTHONSAFEPATH=1 CUDA_VISIBLE_DEVICES= timeout 300 ~/.local/bin/uv run --offline --no-sync python -c 'from ignition.cli.runtime import binary; print(binary())') && test \"\$(sha256sum < \"\$b\" | cut -c1-64)\" = \"\$(jq -er .binary_sha256 ../../../native/$arm/manifest.json)\" && echo \"\$b\""
 if [[ $r == 0 ]]; then bash -ec "$cmd"; bash -ec "$probe" > "$out/binary-0"; else peer "$cmd"; peer "$probe" > "$out/binary-1"; fi
 grep -qx "$PWD/$stack_dir/flare/flare-cli/target/release/flare" "$out/binary-$r"
done
date -u +%FT%TZ > "$out/built"
echo "serving arm $arm built and verified on both ranks"
