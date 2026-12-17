# Usage: bash preflight.sh RANK   (on that rank's own host; production C running after window 1)
# Window 1's C backup, the V arm and the vision core are present and intact here; records this host's store identity.
source "$(dirname "$0")/common.sh"
rank=$1
[[ $rank =~ ^[01]$ && $(id -un) == nvidia && ! -e $marker && ! -e local/production-pending.json ]]
[[ ! -e $e/store-id-$rank && ! -e $e/preflight-$rank.json && ! -e $e/original-store ]]
(cd "$e" && sha256sum --quiet -c SHA256SUMS)
(cd "$d" && sha256sum --quiet -c SHA256SUMS)
backup_ok
arm=$(varm)
[[ $arm =~ ^[a-f0-9]{64}$ && $arm != "$control" ]]
(cd native && sha256sum --quiet -c "../$d/capped.digest")
jq -e --arg r "$rev" --arg s "$cap_sha" '.flare_binary_revision==$r and .patch_sha256==$s and .supports_mixed_prefill_cap==true' "native/$arm/manifest.json" > /dev/null
for f in accepted-core.json recipe-flare-glm53.json; do test -s "$d/vision/$f"; done
jq -e '.vision==true and .image_concurrency==1' "$d/vision/recipe-flare-glm53.json" > /dev/null
core=$(jq -er .core_id "$d/vision/accepted-core.json")
[[ $rank != 0 ]] || echo "$(jq -er .core_primary_sha256 "$d/vision/accepted-core.json")  $(jq -er .core_primary "$d/vision/accepted-core.json")" | sha256sum --quiet -c
r=$(jq -er .export_receipt "$d/vision/accepted-core.json")
[[ $(sha256sum "$r" | cut -c1-64) == "$(jq -er .export_receipt_sha256 "$d/vision/accepted-core.json")" ]]
for f in $kit_files; do test -s "$d/kit/$f"; done
# C's backup decision has every field the V decision is built from (pin.py), and live production is C.
jq -e 'has("checkpoint_revision") and .minimum_kv_tokens==2300000 and (.full_qualification_kv_target|type)=="number" and (.open_gates|type)=="array"
 and (.open_gates|length)>0 and (.rollback|type)=="string" and .schema==1' "$d/before/local/production-decision.json" > /dev/null
py "$d/verify.py" "$rank" "$control" 512 > "$e/preflight-identity-$rank.json"
py scripts/flare_production.py verify --rank "$rank" | jq -e --arg c "$control" '.native_arm==$c' > /dev/null
sha256sum --quiet -c "$d/tracked.sha256"
[[ -d prefix-cache && ! -L prefix-cache ]]
# Room for two retained V stores beside C's, and the launcher's 2x200G headroom.
test "$(df --output=avail -k prefix-cache | tail -1)" -gt $((700 * 1024 * 1024))
stat -c '%d %i' prefix-cache > "$e/store-id-$rank.tmp"
mv "$e/store-id-$rank.tmp" "$e/store-id-$rank"
jq -n --argjson r "$rank" --arg arm "$arm" --arg core "$core" --arg store "$(cat "$e/store-id-$rank")" \
 '{rank: $r, arm: $arm, core: $core, store: $store}' > "$e/preflight-$rank.json"
echo "rank $rank deploy preflight passed: V arm $arm, vision core $core"
