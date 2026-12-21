# Usage: bash inspect.sh RANK   (after build.sh published the T arm on this rank)
# CPU-only: digest, manifest contract, doctor, signed inspection of V's vision core with the T binary, flag surface.
source "$(dirname "$0")/common.sh"
rank=$1
[[ $rank =~ ^[01]$ ]]
arm=$(tarm)
[[ $arm =~ ^[a-f0-9]{64}$ ]]
source scripts/flare_env.sh
bin="native/$arm/flare"
(cd native && sha256sum --quiet -c "../$e/stock.digest")
jq -e --arg r "$trev" --arg k "$(cat "$e/kit-commit")" '.flare_binary_revision==$r and .kit_commit==$k and (has("patch_path")|not)' \
 "native/$arm/manifest.json" > /dev/null
[[ $(jq -er .core_id local/accepted-core.json) == "$core" ]]
timeout 60 "$bin" doctor > "$e/doctor-$rank.log" 2>&1
timeout 180 "$bin" inspect --rank "$rank" --json --graphs --publisher-keys "$PWD/development-publisher.json" --trust-store "$PWD/trust.toml" "$(jq -er .core_primary local/accepted-core.json)" > "$e/inspect-$rank.json"
# The vision core exports RoCE proxy ABI 15 (flare_arm_evidence.CORE_ABIS); v0.7.8 keeps ABI 15.
jq -e --argjson r "$rank" '.core != null and (.ranks[]|select(.rank==$r or .roce.rank==$r)|.roce.proxy_abi==15 and ((.roce.counters_bytes // 1) > 0))' "$e/inspect-$rank.json" > /dev/null
"$bin" run --help > "$e/help-$rank.txt"
while read -r opt; do grep -qF -- "$opt" "$e/help-$rank.txt" || { echo "missing $opt"; exit 1; }; done < "$e/flags"
if grep -qF -- --scheduler-mixed-prefill-max-tokens "$e/help-$rank.txt"; then echo "unexpected cap flag"; exit 1; fi
echo "rank $rank signed inspection, doctor and flag surface passed"
