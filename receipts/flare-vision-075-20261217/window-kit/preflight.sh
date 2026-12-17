# Usage: bash preflight.sh RANK   (production running; snapshots only)
source "$(dirname "$0")/common.sh"
rank=$1
[[ $(id -un) == nvidia && ! -e $marker && ! -e local/production-pending.json ]]
[[ ! -e "$d/before" && ! -e "$d/backup.sha256" && ! -e "$dropin" && ! -e "$d/capped" && ! -e $stack_dir ]]
test "$(df --output=avail -k . | tail -1)" -gt $((850 * 1024 * 1024))
systemctl --user is-active --quiet "b12x-flare@$rank.service"
test "$(cat /proc/sys/vm/min_free_kbytes)" == 1048576
test -x "$upy"
(cd "$d" && sha256sum --quiet -c SHA256SUMS)
sha256sum --quiet -c "$d/tracked.sha256"
# The crates for the a0df39ba build are already in the cargo cache (same Cargo.lock as 395a4a21).
source scripts/flare_env.sh
py "$d/verify.py" "$rank" "$control" 512 > "$d/before-identity-$rank.json"
echo "4efbb28c77e0477a6acdd64f5ba930cd6675cd34fed06187c4c5c1062882af56  $(jq -er .core_primary local/accepted-core.json)" | sha256sum --quiet -c
py scripts/flare_production.py verify --rank "$rank" > "$d/control-pin-check-$rank.json"
jq -e --arg id "$control" '.native_arm==$id' "$d/control-pin-check-$rank.json" > /dev/null
mkdir "$d/before"
[[ -e .env.bak-vision-075-w1 ]] || cp -p .env .env.bak-vision-075-w1
for f in $kit_files; do if [[ -e $f ]]; then echo "$f"; fi; done > "$d/before/present.txt"
for f in $(cat "$d/before/present.txt"); do [[ " $snap_files " == *" $f "* ]]; done
for f in $snap_files; do if [[ -e $f ]]; then echo "$f"; fi; done > "$d/before/snap-present.txt"
cp -p --parents $(cat "$d/before/snap-present.txt") "$d/before/"
sha256sum $(cat "$d/before/snap-present.txt") > "$d/snapshot.sha256"
(cd "$d/before" && sha256sum --quiet -c ../snapshot.sha256)
# Completion receipt, written last; recovery and the pre-stop check refuse a backup without it.
(cd "$d" && sha256sum snapshot.sha256 before/present.txt before/snap-present.txt) > "$d/backup.sha256.tmp"
mv "$d/backup.sha256.tmp" "$d/backup.sha256"
backup_ok
echo "rank $rank preflight and backup complete"
