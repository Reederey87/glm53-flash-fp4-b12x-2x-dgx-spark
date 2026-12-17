# Usage: bash export.sh text|vision   (head; both ranks staged and stopped)
source "$(dirname "$0")/common.sh"
v=$1
[[ $v == text || $v == vision ]]
[[ $(cat "$marker") == "$label" ]]
out=$d/$v
mkdir "$out"
a=$(peer "~/.local/bin/uv run --offline --no-project --python /usr/bin/python3 python $d/recipe.py $v")
b=$(py "$d/recipe.py" "$v")
[[ "$a" == "$b" ]]
echo "$b" > "$out/recipe.json"
cp -p recipes/flare-glm53.json "$out/recipe-flare-glm53.json"
[[ $(systemctl --user show b12x-flare-prepare@0.service -p ActiveState --value) =~ ^(inactive|failed)$ ]]
[[ $(peer 'systemctl --user show b12x-flare-prepare@1.service -p ActiveState --value') =~ ^(inactive|failed)$ ]]
py "$d/release.py" > "$out/release0.json"
peer "~/.local/bin/uv run --offline --no-project --python /usr/bin/python3 python $d/release.py" > "$out/release1.json"
py scripts/flare_production.py wait-memory --deadline 600
grep -E '^(MemFree|MemAvailable|Cached)' /proc/meminfo > "$out/prestart0"
peer "grep -E '^(MemFree|MemAvailable|Cached)' /proc/meminfo" > "$out/prestart1"
lines=$(wc -l < logs/prepare-rank0.log)
lines1=$(peer "wc -l < logs/prepare-rank1.log")
date -u +%FT%TZ > "$out/start-time"
rc=0
systemctl --user start b12x-flare-prepare@0.service || rc=$?
date -u +%FT%TZ > "$out/end-time"
systemctl --user show b12x-flare-prepare@0.service -p Result -p InvocationID -p ExecMainStatus > "$out/unit0"
peer 'systemctl --user show b12x-flare-prepare@1.service -p Result -p InvocationID -p ExecMainStatus' > "$out/unit1"
tail -n +"$((lines + 1))" logs/prepare-rank0.log > "$out/prepare-rank0.log"
# Rank-specific evidence stays on its rank: the worker keeps its log and exit receipt; the head gets
# the applied-patch lines and the receipt digest.
peer "mkdir -p $d/$v && tail -n +$((lines1 + 1)) logs/prepare-rank1.log > $d/$v/prepare-rank1.log"
peer "grep '^{\"export_fixes_sha256\"' $d/$v/prepare-rank1.log || true" > "$out/applied-rank1.jsonl"
grep '^{"export_fixes_sha256"' "$out/prepare-rank0.log" > "$out/applied-rank0.jsonl" || true
# Both variants apply the one stack-075 fix (Flare #954); only vision adds the A16 patch. One applied line per rank.
vis='patches/stack-075/recipes-glm53-vision-a16.patch'
want=$(jq -c --arg p "$vis" --arg v "$v" --arg f "${pin[flare]}" '[.patches[]|select(.status=="export-fix" and .flare_revision==$f)] as $x | [.patches[]|select(.path==$p)] as $y
 | {export_fixes_sha256: [$x[].sha256]} + (if $v=="vision" then {recipes_patch_sha256: $y[0].sha256} else {} end)
 + {patched_sha256: (([$x[]|{(.source): .patched_sha256}]|add) + (if $v=="vision" then {"hyperflare_recipes/recipes/glm53/vision.py": $y[0].patched_sha256} else {} end))}' patches/MANIFEST.json)
[[ $(jq '.export_fixes_sha256|length' <<<"$want") == 1 ]]
for r in 0 1; do
 [[ $(wc -l < "$out/applied-rank$r.jsonl") == 1 ]]
 [[ $(jq -cS . "$out/applied-rank$r.jsonl") == "$(jq -cS . <<<"$want")" ]]
done
[[ $rc == 0 ]]
grep -q '^Result=success' "$out/unit0"
grep -q '^Result=success' "$out/unit1"
# Each rank's own native exit receipt for this run: clean exit, no forced kill.
bash "$d/exitcheck.sh" 0 prepare "$out/prepare-rank0.log" > "$out/exit0.sha256"
peer "bash $d/exitcheck.sh 1 prepare $d/$v/prepare-rank1.log" > "$out/exit1.sha256"
receipt=$(sed -n 's/^Export provenance awaiting acceptance: //p' "$out/prepare-rank0.log" | tail -1)
[[ $receipt == /home/nvidia/b12x-flare/local/export-rank0-*.json && -f $receipt ]]
cp -p "$receipt" "$out/receipt.json"
py "$d/accept.py" "$v" "$receipt" > "$out/accept.json"
echo "export $v complete: $(jq -c . "$out/accept.json")"
