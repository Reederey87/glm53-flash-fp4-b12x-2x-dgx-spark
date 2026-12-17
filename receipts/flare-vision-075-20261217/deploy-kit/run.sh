# Usage: systemd-run --user --unit=vision-075-deploy -p TimeoutStopSec=21600 -p KillMode=mixed \
#          --working-directory=/home/nvidia/b12x-flare bash local/vision-075-deploy-20261217/run.sh C_OWNER_INVOCATION keep|revert
# Deploy V (switch C -> V with a fresh store; C's store is kept aside on each host), then qualify production V live:
# speed matrix and mixed load (as window1 measured C in cp0-cp3), then the image phases (solo -> matrix with a fresh
# store -> replay keeping it -> COCO128). verdict.py decides KEEP or REVERT. REVERT, any failed step, or stopping this
# unit returns production to C (switch.sh revert control original); a failed switch fails back to C on its own.
# Policy keep (owner decision 2026-12-17): V stays in production whatever the verdict, as long as V serves (owner
# active, V identity on both ranks, health, image modality); the verdict is recorded and reported. Only a V that
# cannot serve is reverted to C. Policy revert: the pre-registered automatic revert above.
source "$(dirname "$0")/common.sh"
export PYTHONPATH=$PWD/scripts
id=$1 policy=$2
[[ $policy =~ ^(keep|revert)$ ]]
[[ $id =~ ^[0-9a-f]{32}$ && $(systemctl --user show "$owner" -p InvocationID --value) == "$id" && ! -e $marker ]]
(cd "$e" && sha256sum --quiet -c SHA256SUMS)
peer "cd $e && sha256sum --quiet -c SHA256SUMS"
# Both ranks passed the deploy preflight (store identity, backup, V inputs, disk) on their own hosts.
# Each receipt binds that rank to the window-1 V arm, the vision core and its own saved store identity.
v_core=$(jq -er .core_id "$d/vision/accepted-core.json")
v_arm=$(varm)
for r in 0 1; do
 if [[ $r == 0 ]]; then rec=$(cat "$e/preflight-0.json"); sid=$(cat "$e/store-id-0")
 else rec=$(peer "cat $e/preflight-1.json"); sid=$(peer "cat $e/store-id-1"); fi
 jq -e --argjson r "$r" --arg c "$v_core" --arg a "$v_arm" --arg s "$sid" \
  '($s|length)>0 and .rank==$r and .core==$c and .arm==$a and .store==$s' <<<"$rec" > /dev/null
done
for c in cp0 cp3; do (cd "$baseline/$c" && sha256sum --quiet -c files.sha256); done
sha256sum --quiet -c "$e/bench.sha256"
echo "61e5e3028863d8ffc3b81d6a514603954889f0edd5e4b44c4ce60b2da99aeb8e  $client/coco128.zip" | sha256sum --quiet -c
(cd "$client" && sha256sum --quiet -c) <<'EOF2'
cc88b34a0afcba2f8ea8c046bc9d585173508c69d29742d407b1fdc23f02a3fb  scripts/flare_vision_smoke.py
600f8a395e3874b00ef9cf758699009b8741b5bde559d761be4da28b056d895d  scripts/flare_vision_coco.py
EOF2
[[ -d $client/.venv && ! -e $e/live && ! -e $e/halt && ! -e $e/manual ]]
c_ok() { # both ranks serve C: owner up with its watchdog, identity, tracked files, no kit files that were absent
 local r   # before, original store back. Explicit returns and exits: callers use it in || lists.
 [[ $(systemctl --user show "$owner" -p ActiveState --value) == active && $(systemctl --user show "$owner" -p SubState --value) == exited ]] || return 1
 systemctl --user is-active --quiet "$watch.timer" || return 1
 py "$d/verify.py" 0 "$control" 512 > /dev/null || return 1
 peer "~/.local/bin/uv run --offline --no-project --python /usr/bin/python3 python $d/verify.py 1 $control 512 > /dev/null" || return 1
 for r in 0 1; do
  cmd="set -e; test -s $d/before/present.txt; test -s $e/store-id-$r; sha256sum --quiet -c $d/tracked.sha256; test ! -e $e/original-store; test \"\$(stat -c '%d %i' prefix-cache)\" = \"\$(cat $e/store-id-$r)\"; for f in $kit_files; do grep -qxF \"\$f\" $d/before/present.txt || test ! -e \"\$f\" || exit 1; done"
  if [[ $r == 0 ]]; then bash -c "$cmd" || return 1; else peer "($cmd)" || return 1; fi
 done
 curl -m 8 -fsS localhost:8001/health | jq -e '.status=="ok"' > /dev/null
}
c_ok || { echo "production is not C as window 1 left it"; exit 1; }
out=$PWD/$e/live
mkdir "$out"
run=vision-eval-20261215
term=0
reap() { local r=0; while :; do wait "$1" && { r=0; break; }; r=$?; kill -0 "$1" 2>/dev/null || break; done; return "$r"; }
stopping() { [[ $term == 0 ]] || exit 143; }
guarded() { # NAME DIR CMD...: run CMD in DIR under guard.sh; output to $out/NAME.log
 local name=$1 dir=$2; shift 2
 stopping
 (cd "$dir" && exec "$@") > "$out/$name.log" 2>&1 &
 local job=$!
 bash "$e/guard.sh" "$job" "$id" "$out/$name-memory" &
 local guard=$! rc=0
 reap "$job" || rc=$?
 reap "$guard" || rc=1
 echo "$(date -u +%FT%TZ) $name rc=$rc"
 stopping
 return "$rc"
}
mem_ok() { # MemFree >= 1.5 GiB on both hosts
 local q='awk "/^MemFree:/{print \$2}" /proc/meminfo'
 [[ $(bash -c "$q") -ge 1572864 && $(peer "$q") -ge 1572864 ]]
}
live_v() { # the expected owner serves V on both ranks, healthy, image-capable, no halt (explicit returns: callers use it in an || list, where errexit is off)
 [[ ! -e $e/halt && ! -e $marker && $(systemctl --user show "$owner" -p InvocationID --value) == "$id" ]] || return 1
 [[ $(systemctl --user show "$owner" -p SubState --value) == exited ]] || return 1
 systemctl --user is-active --quiet "$watch.timer" || return 1
 py "$e/verify2.py" 0 > "$out/$1-identity0.json" || return 1
 peer "~/.local/bin/uv run --offline --no-project --python /usr/bin/python3 python $e/verify2.py 1" > "$out/$1-identity1.json" || return 1
 curl -m 8 -fsS localhost:8001/health | jq -e '.status=="ok"' > /dev/null || return 1
 curl -m 8 -fsS localhost:8001/v1/models | jq -c '.data[0] | {id, flare}' > "$out/$1-models.json" || return 1
 jq -e '.flare.input_modalities == ["text","image"]' "$out/$1-models.json" > /dev/null || return 1
 mem_ok || return 1
}
v_serving() { # policy keep: the owner (any invocation) serves V on both ranks, healthy, image-capable
 [[ ! -e $marker && $(systemctl --user show "$owner" -p ActiveState --value) == active ]] || return 1
 [[ $(systemctl --user show "$owner" -p SubState --value) == exited ]] || return 1
 py "$e/verify2.py" 0 > /dev/null || return 1
 peer "~/.local/bin/uv run --offline --no-project --python /usr/bin/python3 python $e/verify2.py 1 > /dev/null" || return 1
 curl -m 8 -fsS localhost:8001/health | jq -e '.status=="ok"' > /dev/null || return 1
 curl -m 8 -fsS localhost:8001/v1/models | jq -e '.data[0].flare.input_modalities == ["text","image"]' > /dev/null || return 1
}
check() { # LABEL: after a launch: identity, modality, pool, post-load memory, API smoke; settle 120 s guarded by checks
 live_v "$1"
 curl -m 8 -fsS localhost:8001/metrics | grep -E '^flare_(total_kv_tokens|total_kv_pages|kv_page_tokens) ' > "$out/$1-pool"
 grep -E '^(MemFree|MemAvailable):' /proc/meminfo > "$out/$1-postload0"
 peer "grep -E '^(MemFree|MemAvailable):' /proc/meminfo" > "$out/$1-postload1"
 jq -e 'length==7 and all(.[]; .passed==true)' "local/production-smoke-$id.json" > /dev/null
 for _ in 1 2 3 4; do
  sleep 30; stopping
  [[ ! -e $e/halt && $(systemctl --user show "$owner" -p InvocationID --value) == "$id" ]]
  curl -m 8 -fsS localhost:8001/health | jq -e '.status=="ok"' > /dev/null
  mem_ok
 done
 idle
}
switch() { # LABEL STORE: restart V with a fresh or kept store; follow the new owner
 stopping
 bash "$e/switch.sh" "$1" vision "$2" "$id" > "$out/switch-$1.log" 2>&1
 id=$(systemctl --user show "$owner" -p InvocationID --value)
 [[ $id =~ ^[0-9a-f]{32}$ ]]
 stopping
}
decision=REVERT deployed=0
finish() {
 rc=$?
 trap - EXIT
 trap '' TERM INT
 set +e
 echo "$(date -u +%FT%TZ) run exit rc=$rc decision=$decision"
 if [[ $rc == 0 && $decision == KEEP && $term == 0 && ! -e $e/halt && ! -e $e/manual
       && $(systemctl --user show "$owner" -p InvocationID --value) == "$id" ]]; then echo "production stays V"; exit 0; fi
 if [[ -e $e/manual ]]; then echo "a failback needs manual recovery ($(cat "$e/manual")); not reverting"; exit 4; fi
 if [[ $deployed == 0 ]] || c_ok; then echo "production is C (not deployed, or a switch failed back)"; exit $(( rc == 0 ? 3 : rc )); fi
 if [[ $policy == keep ]]; then
  for i in 1 2 3; do
   if v_serving; then
    systemctl --user is-active --quiet "$watch.timer" || systemctl --user start "$watch.timer"
    echo "policy keep: V stays in production (decision=$decision rc=$rc term=$term); owner $(systemctl --user show "$owner" -p InvocationID --value)"
    exit 5
   fi
   echo "policy keep: V not serving (check $i/3)"; [[ $i == 3 ]] || sleep 60
  done
  echo "policy keep: V cannot serve; reverting to C"
 fi
 if [[ -e $marker && ! $(cat "$marker") =~ ^vision-075-deploy-(deploy|vm|vr|revert|failback)$ ]]; then
  echo "foreign marker ($(cat "$marker")); not reverting; manual check required" | tee "$e/manual"; exit 2
 fi
 for i in 1 2; do
  cur=$(systemctl --user show "$owner" -p InvocationID --value)
  [[ $cur =~ ^[0-9a-f]{32}$ ]] || cur=-
  bash "$e/switch.sh" revert control original "$cur" > "$out/switch-revert-$i.log" 2>&1
  c_ok && { echo "production reverted to C and verified on both ranks"; exit $(( rc == 0 ? 3 : rc )); }
  if [[ -e $e/manual ]]; then echo "revert attempt $i needs manual recovery ($(cat "$e/manual"))"; exit 4; fi
  echo "revert attempt $i did not verify C; see $out/switch-revert-$i.log"
  [[ $i == 2 ]] || sleep 60
 done
 echo "REVERT NOT VERIFIED after 2 attempts: manual recovery required" | tee "$e/manual"
 exit 4
}
trap finish EXIT
trap 'term=1; { echo "stop requested $(date -u +%FT%TZ)" >> "$e/halt"; } 2>/dev/null || true' TERM INT
# 0. Deploy. A failed switch fails back to C on its own.
deployed=1
switch deploy fresh
# 1. Text speed and mixed load on the deployed V (fresh store), exactly as window1 measured C.
check deploy
v=$out/v1; mkdir "$v"
cp "$out/deploy-pool" "$v/pool"
curl -m 10 -fsS localhost:8001/metrics > "$v/before"
uvp=(~/.local/bin/uv run --offline --no-project --python /usr/bin/python3 python)
guarded speed "$PWD" "${uvp[@]}" scripts/flare_bench.py --engine flare --seed 2026121302 --slot-cap 4 \
 --base http://127.0.0.1:8001 --tokenizer "$tok" --out "$v/speed.jsonl" --reps 3
idle
guarded mixed "$PWD" "${uvp[@]}" scripts/flare_mixed_bench.py --policy balanced --run-id vision074-20261214 \
 --base http://127.0.0.1:8001 --tokenizer "$tok" --out "$v/mixed.jsonl" --reps 3
idle
curl -m 10 -fsS localhost:8001/metrics > "$v/after"
# 2. Image phases. A failing phase is recorded and ends the image run; verdict.py then reverts.
declare -A phase=()
cl=(~/.local/bin/uv run --locked --offline --group vision python)
img() { local name=$1; shift; phase[$name]=0; guarded "$name" "$client" "${cl[@]}" "$@" || phase[$name]=$?; [[ ${phase[$name]} == 0 ]]; }
images() {
 img solo scripts/flare_vision_smoke.py solo --run "$run" --out "$out/solo.json" || return 0
 switch vm fresh; check vm
 img matrix scripts/flare_vision_smoke.py matrix --run "$run" --prior "$out/solo.json" --baseline-p99-s "$c_p99_s" --out "$out/matrix.json" || return 0
 switch vr keep; check vr
 img replay scripts/flare_vision_smoke.py replay --run "$run" --prior "$out/matrix.json" --out "$out/replay.json" || return 0
 img coco scripts/flare_vision_coco.py coco128.zip --out "$out/coco" || return 0
}
images
coco=false
if [[ -s $out/coco/scores.json ]]; then coco=$(jq '.summary.passed == true' "$out/coco/scores.json"); fi
for p in solo matrix replay coco; do echo "$p ${phase[$p]:-missing}"; done | jq -Rn --argjson coco "$coco" \
 '{phases: ([inputs | split(" ") | {(.[0]): {rc: (if .[1]=="missing" then -1 else (.[1]|tonumber) end)}}] | add), coco_passed: $coco}' > "$out/images.json"
# 3. Verdict against today's C.
vr=0
py "$e/verdict.py" "$out" > "$out/verdict.line" || vr=$?
cat "$out/verdict.line"
[[ $vr == 0 || $vr == 3 ]]
decision=$(jq -er .decision "$out/verdict.json")
[[ $decision == KEEP || $decision == REVERT ]]
echo "$(date -u +%FT%TZ) live verdict $decision"
# 4. KEEP only while the measured production is still the one serving.
if [[ $decision == KEEP ]]; then
 live_v final || decision=REVERT
 stopping
fi
[[ $decision == KEEP ]]
