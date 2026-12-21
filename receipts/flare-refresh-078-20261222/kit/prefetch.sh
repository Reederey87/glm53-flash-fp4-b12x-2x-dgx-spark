# Usage: bash prefetch.sh   (head, while production V serves; network, little memory, no GPU)
# v0.7.8 moves one git dependency (tinymp4); fetch every locked crate now so the outage build runs offline.
# Also records V's live serve argv (minus the binary and the cap pair T does not have) for inspect.sh's parse probe.
source "$(dirname "$0")/common.sh"
[[ ! -e $e/prefetch && -s $e/flare.bundle ]]
(cd "$e" && sha256sum --quiet -c SHA256SUMS)   # SHA256SUMS pins the bundle too
# Serving headroom is small (~2.4 GB available): refuse to start below 1.5 GiB and cap the fetch's memory.
awk '/^MemAvailable:/ {exit !($2 >= 1572864)}' /proc/meminfo
budget=(systemd-run --user --scope --quiet -p MemoryMax=1G -p MemorySwapMax=0 --)
# Every step that touches the bundle or the crates runs inside the same 1 GiB scope.
"${budget[@]}" git clone -q --no-checkout "$e/flare.bundle" "$e/prefetch"
"${budget[@]}" git -C "$e/prefetch" -c advice.detachedHead=false checkout -q --detach "$trev"
[[ $(git -C "$e/prefetch" rev-parse HEAD) == "$trev" ]]
source scripts/flare_env.sh
export CUDA_VISIBLE_DEVICES=
for m in helios flare-cli; do
 sha256sum "$e/prefetch/$m/Cargo.lock" > "$e/prefetch-$m.lock.sha256"
 "${budget[@]}" cargo fetch --locked --manifest-path "$e/prefetch/$m/Cargo.toml"
 sha256sum --quiet -c "$e/prefetch-$m.lock.sha256"
 CARGO_NET_OFFLINE=true "${budget[@]}" cargo fetch --locked --manifest-path "$e/prefetch/$m/Cargo.toml"
done
pid=$(pgrep -u nvidia -x flare)
[[ $pid =~ ^[0-9]+$ ]]
# Parse-probe input only (identical bytes on both ranks): never used as rank state.
tr '\0' '\n' < "/proc/$pid/cmdline" | tail -n +2 | awk '$0 == "--scheduler-mixed-prefill-max-tokens" {skip=1; next} skip {skip=0; next} {print}' > "$e/parse-argv.tmp"
[[ $(grep -c '^--' "$e/parse-argv.tmp") -ge 20 ]]
if grep -qxF -- --scheduler-mixed-prefill-max-tokens "$e/parse-argv.tmp"; then exit 1; fi
mv "$e/parse-argv.tmp" "$e/parse-argv"
peerq "test -d $e"
timeout -k 5 60 scp -q "$e/parse-argv" nvidia@192.168.177.11:"$PWD/$e/parse-argv"
[[ $(peerq "sha256sum < $e/parse-argv") == "$(sha256sum < "$e/parse-argv")" ]]
echo "crates for $trev cached offline; $(grep -c '^--' "$e/parse-argv") flags recorded for the parse probe"
