# Usage: bash prefetch.sh   (head, while production V serves; network, little memory, no GPU)
# v0.7.8 moves one git dependency (tinymp4); fetch every locked crate now so the outage build runs offline.
# Also records the flag surface the T arm must accept: the live V argv minus the cap flag that T does not have.
source "$(dirname "$0")/common.sh"
[[ ! -e $e/prefetch ]]
(cd "$e" && sha256sum --quiet -c SHA256SUMS)
git clone -q --no-checkout "$e/flare.bundle" "$e/prefetch"
git -C "$e/prefetch" -c advice.detachedHead=false checkout -q --detach "$trev"
[[ $(git -C "$e/prefetch" rev-parse HEAD) == "$trev" ]]
source scripts/flare_env.sh
export CUDA_VISIBLE_DEVICES=
for m in helios flare-cli; do
 sha256sum "$e/prefetch/$m/Cargo.lock" > "$e/prefetch-$m.lock.sha256"
 cargo fetch --locked --manifest-path "$e/prefetch/$m/Cargo.toml"
 sha256sum --quiet -c "$e/prefetch-$m.lock.sha256"
 CARGO_NET_OFFLINE=true cargo fetch --locked --manifest-path "$e/prefetch/$m/Cargo.toml"
done
pid=$(pgrep -u nvidia -x flare)
[[ $pid =~ ^[0-9]+$ ]]
tr '\0' '\n' < "/proc/$pid/cmdline" | grep -E '^--[a-z]' | grep -vxF -- --scheduler-mixed-prefill-max-tokens | sort -u > "$e/flags.tmp"
[[ $(wc -l < "$e/flags.tmp") -ge 20 ]]
mv "$e/flags.tmp" "$e/flags"
peer "test -d $e" && scp -q "$e/flags" nvidia@192.168.177.11:"$PWD/$e/flags"
echo "crates for $trev cached offline; $(wc -l < "$e/flags") flags recorded"
