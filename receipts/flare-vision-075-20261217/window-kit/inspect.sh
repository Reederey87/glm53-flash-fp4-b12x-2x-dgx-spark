# Usage: bash inspect.sh RANK   (after build.sh published the arm on this rank)
# CPU-only: digest, manifest contract, doctor, signed inspection of the production core, and flag surface.
source "$(dirname "$0")/common.sh"
rank=$1
[[ $rank =~ ^[01]$ ]]
arm=$(varm)
[[ $arm =~ ^[a-f0-9]{64}$ ]]
source scripts/flare_env.sh
bin="native/$arm/flare"
(cd native && sha256sum --quiet -c "../$d/capped.digest")
jq -e --arg r "$rev" --arg k "$(cat "$d/kit-commit")" --arg p "$cap_patch" --arg s "$cap_sha" \
 '.flare_binary_revision==$r and .kit_commit==$k and .patch_path==$p and .patch_sha256==$s and .supports_mixed_prefill_cap==true' \
 "native/$arm/manifest.json" > /dev/null
timeout 60 "$bin" doctor > "$d/doctor-$rank.log" 2>&1
timeout 180 "$bin" inspect --rank "$rank" --json --graphs --publisher-keys "$PWD/development-publisher.json" --trust-store "$PWD/trust.toml" "$(jq -er .core_primary local/accepted-core.json)" > "$d/inspect-$rank.json"
jq -e --argjson r "$rank" '.core != null and (.ranks[]|select(.rank==$r or .roce.rank==$r)|.roce.proxy_abi==14 and ((.roce.counters_bytes // 1) > 0))' "$d/inspect-$rank.json" > /dev/null
"$bin" run --help > "$d/help-$rank.txt"
while read -r opt; do grep -qF -- "$opt" "$d/help-$rank.txt" || { echo "missing $opt"; exit 1; }; done < "$d/flags"
echo "rank $rank signed inspection and doctor passed"
