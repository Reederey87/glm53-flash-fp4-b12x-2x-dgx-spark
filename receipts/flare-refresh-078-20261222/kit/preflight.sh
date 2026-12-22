# Usage: bash preflight.sh RANK   (on that rank's own host, while production V serves; snapshots only)
# Backs up the ledger, decision and pin, records this host's store identity and checks the live V identity.
source "$(dirname "$0")/common.sh"
rank=$1
[[ $rank =~ ^[01]$ && $(id -un) == nvidia && ! -e $marker && ! -e local/production-pending.json ]]
[[ ! -e $e/before && ! -e $e/backup.sha256 && ! -e $e/store-id-$rank && ! -e $e/preflight-$rank.json && ! -e $e/original-store ]]
(cd "$e" && sha256sum --quiet -c SHA256SUMS)
test "$(cat /proc/sys/vm/min_free_kbytes)" == 1048576
systemctl --user is-active --quiet "b12x-flare@$rank.service"
py "$e/verify.py" "$rank" v > "$e/preflight-identity-$rank.json"
py scripts/flare_production.py verify --rank "$rank" | jq -e --arg a "$varm" '.native_arm==$a' > /dev/null
[[ $(jq -er .core_id local/accepted-core.json) == "$core" ]]
core_file > "$e/core-file-$rank"   # the copy inspect.sh will check on this rank (exactly one; attempt 1 failed here)
# V's decision has every field the T decision is built from (arm.py).
jq -e --arg a "$varm" --arg r "$vrev" '.schema==1 and .native_arm==$a and .flare_binary_revision==$r and .core_id=="'"$core"'"
 and has("checkpoint_revision") and (.core_primary_sha256|type)=="string" and .minimum_kv_tokens==2300000 and (.full_qualification_kv_target|type)=="number"
 and (.open_gates|type)=="array" and (.open_gates|length)>0 and (.rollback|type)=="string"
 and (has("image_concurrency")|not)' local/production-decision.json > /dev/null
[[ -d prefix-cache && ! -L prefix-cache ]]
# The launcher's 2x200G headroom, the original store kept aside and T's store.
test "$(df --output=avail -k prefix-cache | tail -1)" -gt $((500 * 1024 * 1024))
[[ -e .env.bak-refresh-078 ]] || cp -p .env .env.bak-refresh-078
files=".env local/production-decision.json local/production-pin.json"
mkdir "$e/before"
cp -p --parents $files "$e/before/"
sha256sum $files > "$e/snapshot.sha256"
(cd "$e/before" && sha256sum --quiet -c ../snapshot.sha256)
stat -c '%d %i' prefix-cache > "$e/store-id-$rank.tmp"
mv "$e/store-id-$rank.tmp" "$e/store-id-$rank"
# Completion receipt, written last; every later step refuses a backup without it.
(cd "$e" && sha256sum snapshot.sha256) > "$e/backup.sha256.tmp"
mv "$e/backup.sha256.tmp" "$e/backup.sha256"
backup_ok
jq -n --argjson r "$rank" --arg arm "$varm" --arg core "$core" --arg store "$(cat "$e/store-id-$rank")" \
 '{rank: $r, arm: $arm, core: $core, store: $store}' > "$e/preflight-$rank.json"
echo "rank $rank preflight passed: V arm $varm, core $core, store $(cat "$e/store-id-$rank")"
