# Usage: bash restore.sh RANK   (owner stopped, marker set). Restores production C files; keeps stack-075, the V arm and the new cores.
source "$(dirname "$0")/common.sh"
rank=$1
[[ $rank != 0 || $(cat "$marker") == "$label" ]]
[[ $(systemctl --user show "b12x-flare@$rank.service" -p ActiveState --value) =~ ^(inactive|failed)$ ]]
for u in b12x-flare-prepare@0.service b12x-flare-prepare@1.service; do
 [[ $(systemctl --user show $u -p ActiveState --value) =~ ^(inactive|failed)$ ]]
done
backup_ok
for f in $(cat "$d/before/snap-present.txt"); do
 case $f in .env|local/*) ;; *) install_atomic "$d/before/$f" "$f";; esac
done
for f in $kit_files; do
 if ! grep -qxF "$f" "$d/before/present.txt"; then rm -f "$f"; fi
done
rmdir recipes/flare-075 patches/stack-075 2>/dev/null || true
for f in local/production-pin.json local/production-decision.json local/accepted-core.json; do cmp "$f" "$d/before/$f"; done
before=$(stat -c %s "$d/before/.env")
cmp -n "$before" .env "$d/before/.env"
if ! grep -qx "FLARE_NATIVE_ARM=$control" <<< "$(tail -n 3 .env)"; then
cat >> .env <<LEDGER

# --- vision-075-20261217 window 1 restore $(date -u +%FT%TZ) ---
# Restore production C after the export window. New cores retained under cores/, not served.
FLARE_NATIVE_ARM=$control
FLARE_SCHEDULER_MIXED_PREFILL_MAX_TOKENS=512
LEDGER
fi
sha256sum --quiet -c "$d/tracked.sha256"
py "$d/release.py" > "$d/restore-release-$rank.json" || echo "advisory page-cache release failed on rank $rank"
rm -f "$dropin"
systemctl --user daemon-reload
# Production verification is mandatory; persisting its output is evidence only.
pin_check=$(py scripts/flare_production.py verify --rank "$rank")
jq -e --arg id "$control" '.native_arm==$id' <<< "$pin_check" > /dev/null
echo "$pin_check" > "$d/restore-pin-check-$rank.json" || echo "restore pin-check evidence not written on rank $rank"
echo "rank $rank restored"
