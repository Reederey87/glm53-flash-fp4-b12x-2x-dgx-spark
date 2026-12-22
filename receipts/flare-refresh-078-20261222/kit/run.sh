# Usage: systemd-run --user --unit=refresh-078 -p TimeoutStopSec=infinity -p KillMode=mixed \
#          --working-directory=/home/nvidia/b12x-flare bash local/refresh-078-20261222/run.sh V_OWNER_INVOCATION
# The P1-3 window (gate.txt). Stops V, builds stock v0.7.8 (T) offline and checks it against V's core on both ranks,
# measures T (fresh store; 3 starts) and V (fresh throwaway store; 2 starts) with the same clients, restores V with
# its original store (v3), and writes the verdict. It always ends on V: adopting T is a separate owner decision.
# Any failure, or stopping this unit, returns production to V; it acts only on owner invocations it found or started.
# A stop request during a switch is acted on when that switch ends (every switch step has a deadline; the unit has no
# stop timeout, so systemd never kills recovery before it reaches verified V or $e/manual). A window that
# ends before its verdict still writes live/verdict.json: REJECT (a client failed, or T failed) or INCOMPLETE.
source "$(dirname "$0")/common.sh"
export PYTHONPATH=$PWD/scripts REFRESH_078_RUN=1
id=$1
[[ $id =~ ^[0-9a-f]{32}$ && $(systemctl --user show "$owner" -p InvocationID --value) == "$id" && ! -e $marker ]]
(cd "$e" && sha256sum --quiet -c SHA256SUMS)
peer "cd $e && sha256sum --quiet -c SHA256SUMS"
for r in 0 1; do
 if [[ $r == 0 ]]; then rec=$(cat "$e/preflight-$r.json"); sid=$(cat "$e/store-id-$r")
 else rec=$(peer "cat $e/preflight-$r.json"); sid=$(peer "cat $e/store-id-$r"); fi
 jq -e --argjson r "$r" --arg c "$core" --arg a "$varm" --arg s "$sid" \
  '($s|length)>0 and .rank==$r and .core==$c and .arm==$a and .store==$s' <<<"$rec" > /dev/null
done
[[ -s $e/parse-argv && -d $e/prefetch && -s $e/kit-commit && ! -e $e/stock && ! -e $e/owned-ids ]]
peer "test -s $e/parse-argv"
sha256sum --quiet -c "$e/bench.sha256"
echo "61e5e3028863d8ffc3b81d6a514603954889f0edd5e4b44c4ce60b2da99aeb8e  $client/coco128.zip" | sha256sum --quiet -c
(cd "$client" && sha256sum --quiet -c) <<'EOF2'
cc88b34a0afcba2f8ea8c046bc9d585173508c69d29742d407b1fdc23f02a3fb  scripts/flare_vision_smoke.py
600f8a395e3874b00ef9cf758699009b8741b5bde559d761be4da28b056d895d  scripts/flare_vision_coco.py
EOF2
[[ -d $client/.venv && ! -e $e/live && ! -e $e/halt && ! -e $e/manual ]]
out=$PWD/$e/live
term=0 child=
reap() { local r=0; while :; do wait "$1" && { r=0; break; }; r=$?; kill -0 "$1" 2>/dev/null || break; done; return "$r"; }
# A stop request or a guard's halt ends the window at the next step (finish returns production to V).
stopping() { [[ $term == 0 ]] || exit 143; [[ ! -e $e/halt ]] || { echo "halt: $(cat "$e/halt")"; exit 1; }; }
bg() { # LOG CMD...: run CMD in the background so a stop request can interrupt it (the trap kills it)
 local log=$1; shift
 "$@" > "$log" 2>&1 &
 child=$!
 local rc=0
 reap "$child" || rc=$?
 child=
 return "$rc"
}
guarded() { # NAME LIMIT_S DIR CMD...: CMD in DIR under guard.sh and a wall-clock limit; output to $out/NAME.log
 local name=$1 limit=$2 dir=$3; shift 3
 stopping
 (cd "$dir" && exec timeout -k 60 -s TERM "$limit" "$@") > "$out/$name.log" 2>&1 &
 local job=$!
 child=$job
 bash "$e/guard.sh" "$job" "$id" "$out/$name-memory" &
 local guard=$! rc=0 grc=0
 reap "$job" || rc=$?
 reap "$guard" || grc=$?
 child=
 echo "$(date -u +%FT%TZ) $name rc=$rc guard=$grc"
 # A failed client is only one that failed on its own: not stopped by its guard, a halt or a stop request.
 [[ $rc == 0 || $grc != 0 || $term != 0 || -e $e/halt ]] || echo "$name rc=$rc" >> "$out/failed"
 [[ $grc == 0 ]] || rc=1
 stopping
 return "$rc"
}
both_ranks() { # CMD: run on both ranks; a rank that cannot answer is a failure, never a pass
 bash -c "$1" || return 1
 peerq "$1" || return 1
}
v_ok() { # production is V on both ranks with its original store, decision and pin; healthy; watchdog on
 [[ ! -e $marker && $(systemctl --user show "$owner" -p ActiveState --value) == active ]] || return 1
 [[ $(systemctl --user show "$owner" -p SubState --value) == exited ]] || return 1
 systemctl --user is-active --quiet "$watch.timer" || return 1
 timeout -k 10 120 "${uvp[@]}" "$e/verify.py" 0 v > /dev/null || return 1
 peerq "~/.local/bin/uv run --offline --no-project --python /usr/bin/python3 python $e/verify.py 1 v > /dev/null" || return 1
 local r cmd
 for r in 0 1; do
  cmd="test ! -e $e/original-store && test \"\$(stat -c '%d %i' prefix-cache)\" = \"\$(cat $e/store-id-$r)\" && grep -E 'production-(decision|pin)' $e/snapshot.sha256 | sha256sum --quiet -c"
  if [[ $r == 0 ]]; then bash -c "$cmd" || return 1; else peerq "$cmd" || return 1; fi
 done
 curl -m 8 -fsS localhost:8001/health | jq -e '.status=="ok"' > /dev/null
}
switch() { # LABEL VARIANT STORE: one fenced switch; follow the invocation that switch started; settle 120 s
 stopping
 local rc=0 d
 bash "$e/switch.sh" "$1" "$2" "$3" "$id" > "$out/switch-$1.log" 2>&1 || rc=$?
 d=$(ls -d "$e"/switch-"$1"-* 2>/dev/null | tail -1)
 [[ $rc == 0 && -n $d && -s $d/started-id ]] || { echo "switch $1 failed rc=$rc"; return 1; }
 id=$(tail -1 "$d/started-id")
 [[ $(systemctl --user show "$owner" -p InvocationID --value) == "$id" ]] && owned "$id" || { echo "switch $1: owner is not its start"; return 1; }
 cp "$d/pool.txt" "$out/$1-pool"
 cp "$d/smoke.json" "$out/$1-smoke.json"
 local _
 for _ in 1 2 3 4; do
  sleep 30; stopping
  [[ $(systemctl --user show "$owner" -p InvocationID --value) == "$id" ]]
  curl -m 8 -fsS localhost:8001/health | jq -e '.status=="ok"' > /dev/null
  mem_ok
 done
 idle
 stopping
}
measure() { # DIR: the same text clients on whichever arm serves (pinned digests, seeds and served model)
 local v=$1 n
 n=$(basename "$v")
 mkdir "$v"
 curl -m 10 -fsS localhost:8001/metrics > "$v/before"
 guarded "$n-speed" 10800 "$PWD" "${uvp[@]}" scripts/flare_bench.py --engine flare --seed 2026121302 --slot-cap 4 \
  --base http://127.0.0.1:8001 --tokenizer "$tok" --out "$v/speed.jsonl" --reps 3
 idle
 guarded "$n-mixed" 3600 "$PWD" "${uvp[@]}" scripts/flare_mixed_bench.py --policy balanced --run-id vision074-20261214 \
  --base http://127.0.0.1:8001 --tokenizer "$tok" --out "$v/mixed.jsonl" --reps 3
 idle
 guarded "$n-arrival" 3600 "$PWD" "${uvp[@]}" scripts/flare_arrival_bench.py --model nvidia/GLM-5.3-Flash-FP4-Local \
  --base http://127.0.0.1:8001 --tokenizer "$tok" --out "$v/arrival.jsonl"
 idle
 curl -m 10 -fsS localhost:8001/metrics > "$v/after"
}
phase=preflight decision=none
finish() {
 rc=$?
 trap - EXIT
 trap '' TERM INT
 set +e
 [[ -z $child ]] || kill -TERM "$child" 2>/dev/null
 echo "$(date -u +%FT%TZ) run exit rc=$rc phase=$phase verdict=$decision"
 # The window ended before its verdict: say so in the verdict receipt (adopt accepts neither of these).
 if [[ $phase =~ ^(t|v|restore|verdict)$ && ! -s $out/verdict.json ]]; then
  # REJECT: a client failed on its own (either arm), or T (or the verdict) failed without a stop request: a T switch
  # or check failure, or a guard stop rule that names the serving arm (memory, owner restart, health), with the worker
  # reachable now. INCOMPLETE: a stop request, an operator halt, a worker unreachable (by a guard, or now), or any
  # V-side stop without a failed client.
  why=INCOMPLETE
  if [[ -s $out/failed ]]; then why=REJECT
  elif [[ $term == 0 && $phase =~ ^(t|verdict)$ ]] && peerq true \
       && { [[ ! -e $e/halt ]] || grep -qE '^(MemFree stop rule|owner restarted|health failed)' "$e/halt"; }; then why=REJECT
  fi
  jq -n --arg d "$why" --arg p "$phase" --argjson rc "$rc" --arg f "$(cat "$out/failed" 2>/dev/null)" \
   '{decision: $d, ended_early: true, phase: $p, rc: $rc, failed_steps: $f, observed_kv_tokens: null}' > "$out/verdict.json"
 fi
 if [[ -e $e/manual ]]; then echo "manual recovery required ($(cat "$e/manual")); not touching production"; exit 4; fi
 if [[ -e $marker && ! $(cat "$marker") =~ $ours ]]; then
  echo "foreign marker ($(cat "$marker")); not touching production" | tee "$e/manual"; exit 2
 fi
 # Before V was stopped: give V back as it was (marker off, watchdog on).
 if [[ $phase == draining ]]; then
  [[ $(cat "$marker" 2>/dev/null) == refresh-078-build ]] && rm "$marker"
  systemctl --user start "$watch.timer"
 fi
 if v_ok; then echo "production is V"; exit "$rc"; fi
 # Stopped for the build and no rank changed: both ranks positively unchanged, then start V as it was.
 if [[ $phase == build ]] && ! ls -d "$e"/switch-* > /dev/null 2>&1 \
    && both_ranks "test ! -e $e/original-store && test -z \"\$(ls -d $e/t1-* 2>/dev/null)\" && grep -E 'production-(decision|pin)|\\.env' $e/snapshot.sha256 | sha256sum --quiet -c" \
    && [[ $(systemctl --user show b12x-flare@0.service -p ActiveState --value) =~ ^(inactive|failed)$ ]] \
    && [[ $(peerq 'systemctl --user show b12x-flare@1.service -p ActiveState --value') =~ ^(inactive|failed)$ ]]; then
  timeout -k 10 300 "${uvp[@]}" "$e/release.py" || true
  PEER_LIMIT=300 peer "~/.local/bin/uv run --offline --no-project --python /usr/bin/python3 python $e/release.py" || true
  [[ $(cat "$marker" 2>/dev/null) == refresh-078-build ]] && rm "$marker"
  systemctl --user reset-failed "$owner" 2>/dev/null
  start_owner "$e/owned-ids"
  systemctl --user start "$watch.timer"
  v_ok && { echo "build phase ended; V restarted unchanged"; exit $(( rc == 0 ? 3 : rc )); }
 fi
 for i in 1 2; do
  cur=$(systemctl --user show "$owner" -p InvocationID --value)
  state=$(systemctl --user show "$owner" -p ActiveState --value)
  if [[ $state == active ]] && ! owned "$cur"; then
   echo "owner invocation $cur was not started by this window; not touching it" | tee "$e/manual"; exit 4
  fi
  [[ $cur =~ ^[0-9a-f]{32}$ && $state == active ]] || cur=-
  bash "$e/switch.sh" revert v original "$cur" > "$out/switch-revert-$i.log" 2>&1
  v_ok && { echo "production returned to V and verified on both ranks"; exit $(( rc == 0 ? 3 : rc )); }
  if [[ -e $e/manual ]]; then echo "revert attempt $i needs manual recovery ($(cat "$e/manual"))"; exit 4; fi
  echo "revert attempt $i did not verify V; see $out/switch-revert-$i.log"
  [[ $i == 2 ]] || sleep 60
 done
 echo "V NOT VERIFIED after 2 attempts: manual recovery required" | tee "$e/manual"
 exit 4
}
# Nothing has changed yet: refuse without touching production.
v_ok || { echo "production is not V as preflight left it"; exit 1; }
mkdir "$out"
echo "$id" > "$e/owned-ids"
trap finish EXIT
trap 'term=1; { echo "stop requested $(date -u +%FT%TZ)" >> "$e/halt"; } 2>/dev/null || true; [[ -z $child ]] || kill -TERM "$child" 2>/dev/null || true' TERM INT
# 0. Drain and stop V under the build marker, then build and check T offline.
phase=draining
(set -C; echo refresh-078-build > "$marker")
systemctl --user stop "$watch.timer" "$watch.service"
for _ in $(seq 120); do stopping; idle && break; sleep 5; done
stopping
[[ $(systemctl --user show "$owner" -p InvocationID --value) == "$id" ]]
phase=build
date -u +%FT%TZ > "$out/stop-time"
systemctl --user stop "$owner"
[[ $(systemctl --user show b12x-flare@0.service -p ActiveState --value) =~ ^(inactive|failed)$ ]]
[[ $(peerq 'systemctl --user show b12x-flare@1.service -p ActiveState --value') =~ ^(inactive|failed)$ ]]
stopping
bg "$out/build.log" timeout -k 120 -s TERM 7200 bash "$e/build.sh"
echo "$(date -u +%FT%TZ) build passed: T arm $(tarm)"
stopping
# 1. T: fresh store (V's store kept aside on each host), startup smoke 8/8 with the image check, then the clients.
phase=t
switch t1 t fresh
measure "$out/t"
cl=(~/.local/bin/uv run --locked --offline --group vision python)
# An image failure is recorded for the verdict (REJECT) and the window goes on; a guard halt aborts it.
rc=0; guarded solo 3600 "$client" "${cl[@]}" scripts/flare_vision_smoke.py solo --run vision-eval-20261215 --out "$out/solo.json" || rc=$?
echo "$rc" > "$out/solo.rc"
idle
rc=0; guarded coco 7200 "$client" "${cl[@]}" scripts/flare_vision_coco.py coco128.zip --out "$out/coco" || rc=$?
echo "$rc" > "$out/coco.rc"
idle
switch t2 t keep
switch t3 t keep
# 2. V: a fresh throwaway store (as T had), the same clients, a second start for the pool.
phase=v
switch v1 v fresh
measure "$out/v"
switch v2 v keep
# 3. V back on its original store, verified; then the verdict.
phase=restore
switch v3 v original
v_ok
phase=verdict
vr=0
timeout -k 10 600 "${uvp[@]}" "$e/verdict.py" "$out" > "$out/verdict.line" || vr=$?
cat "$out/verdict.line"
[[ $vr == 0 || $vr == 3 ]]
decision=$(jq -er .decision "$out/verdict.json")
echo "$(date -u +%FT%TZ) verdict $decision"
