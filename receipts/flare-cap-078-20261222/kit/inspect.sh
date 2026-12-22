# Usage: bash inspect.sh RANK   (after build.sh published the T arm on this rank)
# CPU-only: digest, manifest contract, doctor, signed inspection of V's vision core with the T binary, and a parse probe
# of V's whole serve argv (v0.7.8 hides --rank, --rendezvous and --no-mtp-adaptive-verification from --help).
source "$(dirname "$0")/common.sh"
rank=$1
[[ $rank =~ ^[01]$ && -s $e/parse-argv ]]
arm=$(tarm)
[[ $arm =~ ^[a-f0-9]{64}$ ]]
source scripts/flare_env.sh
bin="native/$arm/flare"
(cd native && sha256sum --quiet -c "../$e/stock.digest")
jq -e --arg r "$trev" --arg k "$(cat "$e/kit-commit")" --arg p "$tpatch" --arg s "$(sha256sum < "$tpatch" | cut -c1-64)" \
 '.flare_binary_revision==$r and .kit_commit==$k and .patch_path==$p and .patch_sha256==$s and .supports_mixed_prefill_cap==true' \
 "native/$arm/manifest.json" > /dev/null
[[ $(jq -er .core_id local/accepted-core.json) == "$core" ]]
timeout 60 "$bin" doctor > "$e/doctor-$rank.log" 2>&1
primary=$(core_file)
timeout 180 "$bin" inspect --rank "$rank" --json --graphs --publisher-keys "$PWD/development-publisher.json" --trust-store "$PWD/trust.toml" "$primary" > "$e/inspect-$rank.json"
jq -e --arg c "$core" '.core.core_id==$c and .core.signatures_verified==true' "$e/inspect-$rank.json" > /dev/null
# The cap bounds solo, terminal, scored and packed prefill, not Mixed graphs (as in V). This core must have no Mixed
# graph, and a solo and a terminal prefill graph of at most 512 tokens, so every prefill during decode fits the cap.
jq -e --argjson r "$rank" 'def solo($k): any(.[]; .kind==$k and .batch_capacity==1
   and (.token_capacity|type)=="number" and .token_capacity >= 1 and .token_capacity <= 512);
 [.ranks[]|select(.rank==$r or .roce.rank==$r)] as $rr
 | ($rr|length)==1 and ($rr[0].execution_graphs|type)=="array"
 and ($rr[0].execution_graphs as $g | ($g|length) > 0 and ($g|map(select(.kind=="mixed"))|length)==0
      and ($g|solo("prefill")) and ($g|solo("terminal_prefill")))' "$e/inspect-$rank.json" > /dev/null
# The vision core exports RoCE proxy ABI 15 (flare_arm_evidence.CORE_ABIS); v0.7.8 keeps ABI 15.
jq -e --argjson r "$rank" '.core != null and (.ranks[]|select(.rank==$r or .roce.rank==$r)|.roce.proxy_abi==15 and ((.roce.counters_bytes // 1) > 0))' "$e/inspect-$rank.json" > /dev/null
# Clap parses argv in order and stops at the first unknown argument: with every V argument valid, the only error is
# the trailing probe. V's argv plus the cap pair (T serves with cap 512) is probed the same way.
probe=--zz-cap-078-parse-probe
mapfile -t args < "$e/parse-argv"
rc=0; timeout 30 "$bin" "${args[@]}" "$probe" > "$e/parse-$rank.txt" 2>&1 || rc=$?
[[ $rc != 0 ]]
grep -qF -- "unexpected argument '$probe'" "$e/parse-$rank.txt"
[[ $(grep -c "unexpected argument" "$e/parse-$rank.txt") == 1 ]]
rc=0; timeout 30 "$bin" "${args[@]}" --scheduler-mixed-prefill-max-tokens 512 "$probe" > "$e/parse-cap-$rank.txt" 2>&1 || rc=$?
[[ $rc != 0 ]]
grep -qF -- "unexpected argument '$probe'" "$e/parse-cap-$rank.txt"
[[ $(grep -c "unexpected argument" "$e/parse-cap-$rank.txt") == 1 ]]
echo "rank $rank signed inspection, doctor and argv parse probe passed"
