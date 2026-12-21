# Usage: systemd-run --user --unit=refresh-078 -p TimeoutStopSec=21600 -p KillMode=mixed \
#          --working-directory=/home/nvidia/b12x-flare bash local/refresh-078-20261222/run.sh V_OWNER_INVOCATION
# The P1-3 window (gate.txt). Stops V, builds stock v0.7.8 (T) offline and checks it against V's core on both ranks,
# then measures T (fresh store; 3 starts) and V (original store; 2 starts) with the same clients, and writes the
# verdict. It always ends on V: adopting T is a separate owner decision (switch.sh adopt t fresh ...).
# Any failure, or stopping this unit, returns production to V; a failed switch fails back to V on its own.
source "$(dirname "$0")/common.sh"
export PYTHONPATH=$PWD/scripts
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
[[ -s $e/flags && -d $e/prefetch && -s $e/kit-commit && ! -e $e/stock ]]
peer "test -s $e/flags"
sha256sum --quiet -c "$e/bench.sha256"
echo "61e5e3028863d8ffc3b81d6a514603954889f0edd5e4b44c4ce60b2da99aeb8e  $client/coco128.zip" | sha256sum --quiet -c
(cd "$client" && sha256sum --quiet -c) <<'EOF2'
cc88b34a0afcba2f8ea8c046bc9d585173508c69d29742d407b1fdc23f02a3fb  scripts/flare_vision_smoke.py
600f8a395e3874b00ef9cf758699009b8741b5bde559d761be4da28b056d895d  scripts/flare_vision_coco.py
EOF2
[[ -d $client/.venv && ! -e $e/live && ! -e $e/halt && ! -e $e/manual ]]
out=$PWD/$e/live
mkdir "$out"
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
v_ok() { # production is V on both ranks with the original store, healthy, watchdog on (explicit returns: used in || lists)
 [[ ! -e $marker && $(systemctl --user show "$owner" -p ActiveState --value) == active ]] || return 1
 [[ $(systemctl --user show "$owner" -p SubState --value) == exited ]] || return 1
 systemctl --user is-active --quiet "$watch.timer" || return 1
 py "$e/verify.py" 0 v > /dev/null || return 1
 peer "~/.local/bin/uv run --offline --no-project --python /usr/bin/python3 python $e/verify.py 1 v > /dev/null" || return 1
 local r cmd
 for r in 0 1; do
  cmd="test ! -e $e/original-store && test \"\$(stat -c '%d %i' prefix-cache)\" = \"\$(cat $e/store-id-$r)\""
  if [[ $r == 0 ]]; then bash -c "$cmd" || return 1; else peer "$cmd" || return 1; fi
 done
 curl -m 8 -fsS localhost:8001/health | jq -e '.status=="ok"' > /dev/null
}
switch() { # LABEL VARIANT STORE: one fenced switch; follow the new owner
 stopping
 bash "$e/switch.sh" "$1" "$2" "$3" "$id" > "$out/switch-$1.log" 2>&1
 id=$(systemctl --user show "$owner" -p InvocationID --value)
 [[ $id =~ ^[0-9a-f]{32}$ ]]
 cp "$(ls -d "$e"/switch-"$1"-* | tail -1)/pool.txt" "$out/$1-pool"
 cp "$(ls -d "$e"/switch-"$1"-* | tail -1)/smoke.json" "$out/$1-smoke.json"
 # Settle 120 s under the same stop rules as the clients.
 local _
 for _ in 1 2 3 4; do
  sleep 30; stopping
  [[ ! -e $e/halt && $(systemctl --user show "$owner" -p InvocationID --value) == "$id" ]]
  curl -m 8 -fsS localhost:8001/health | jq -e '.status=="ok"' > /dev/null
 done
 stopping
}
uvp=(~/.local/bin/uv run --offline --no-project --python /usr/bin/python3 python)
measure() { # DIR: the same text clients on whichever arm serves
 local v=$1
 mkdir "$v"
 curl -m 10 -fsS localhost:8001/metrics > "$v/before"
 guarded "$(basename "$v")-speed" "$PWD" "${uvp[@]}" scripts/flare_bench.py --engine flare --seed 2026121302 --slot-cap 4 \
  --base http://127.0.0.1:8001 --tokenizer "$tok" --out "$v/speed.jsonl" --reps 3
 idle
 guarded "$(basename "$v")-mixed" "$PWD" "${uvp[@]}" scripts/flare_mixed_bench.py --policy balanced --run-id vision074-20261214 \
  --base http://127.0.0.1:8001 --tokenizer "$tok" --out "$v/mixed.jsonl" --reps 3
 idle
 guarded "$(basename "$v")-arrival" "$PWD" "${uvp[@]}" scripts/flare_arrival_bench.py \
  --base http://127.0.0.1:8001 --tokenizer "$tok" --out "$v/arrival.jsonl"
 idle
 curl -m 10 -fsS localhost:8001/metrics > "$v/after"
}
stopped_for_build=0 decision=none
finish() {
 rc=$?
 trap - EXIT
 trap '' TERM INT
 set +e
 echo "$(date -u +%FT%TZ) run exit rc=$rc verdict=$decision"
 if [[ -e $e/manual ]]; then echo "manual recovery required ($(cat "$e/manual")); not touching production"; exit 4; fi
 if v_ok; then echo "production is V"; exit "$rc"; fi
 if [[ -e $marker && ! $(cat "$marker") =~ $ours ]]; then
  echo "foreign marker ($(cat "$marker")); not touching production" | tee "$e/manual"; exit 2
 fi
 # Stopped for the build and no rank changed yet: start V as it was.
 if [[ $stopped_for_build == 1 && ! -e $e/original-store ]] && ! peer "test -e $e/original-store" \
    && ! ls -d "$e"/switch-* > /dev/null 2>&1; then
  [[ $(cat "$marker" 2>/dev/null) == refresh-078-build ]] && rm "$marker"
  systemctl --user reset-failed "$owner" 2>/dev/null
  systemctl --user start "$owner"; systemctl --user start "$watch.timer"
  v_ok && { echo "build phase failed; V restarted unchanged"; exit $(( rc == 0 ? 3 : rc )); }
 fi
 for i in 1 2; do
  cur=$(systemctl --user show "$owner" -p InvocationID --value)
  [[ $cur =~ ^[0-9a-f]{32}$ ]] || cur=-
  bash "$e/switch.sh" revert v original "$cur" > "$out/switch-revert-$i.log" 2>&1
  v_ok && { echo "production returned to V and verified on both ranks"; exit $(( rc == 0 ? 3 : rc )); }
  if [[ -e $e/manual ]]; then echo "revert attempt $i needs manual recovery ($(cat "$e/manual"))"; exit 4; fi
  echo "revert attempt $i did not verify V; see $out/switch-revert-$i.log"
  [[ $i == 2 ]] || sleep 60
 done
 echo "V NOT VERIFIED after 2 attempts: manual recovery required" | tee "$e/manual"
 exit 4
}
trap finish EXIT
trap 'term=1; { echo "stop requested $(date -u +%FT%TZ)" >> "$e/halt"; } 2>/dev/null || true' TERM INT
v_ok || { echo "production is not V as preflight left it"; exit 1; }
# 0. Stop V under the build marker (waiting up to 10 min for in-flight requests), then build and check T.
(set -C; echo refresh-078-build > "$marker")
systemctl --user stop "$watch.timer" "$watch.service"
for _ in $(seq 120); do idle && break; sleep 5; done
stopped_for_build=1
date -u +%FT%TZ > "$out/stop-time"
systemctl --user stop "$owner"
[[ $(systemctl --user show b12x-flare@0.service -p ActiveState --value) =~ ^(inactive|failed)$ ]]
[[ $(peer 'systemctl --user show b12x-flare@1.service -p ActiveState --value') =~ ^(inactive|failed)$ ]]
bash "$e/build.sh" > "$out/build.log" 2>&1
echo "$(date -u +%FT%TZ) build passed: T arm $(tarm)"
stopping
# 1. T: fresh store (V's store kept aside on each host), startup smoke with the image check, then the clients.
switch t1 t fresh
measure "$out/t"
cl=(~/.local/bin/uv run --locked --offline --group vision python)
# An image failure is recorded for the verdict (REJECT) and the window goes on to measure V.
rc=0; guarded solo "$client" "${cl[@]}" scripts/flare_vision_smoke.py solo --run vision-eval-20261215 --out "$out/solo.json" || rc=$?
echo "$rc" > "$out/solo.rc"
rc=0; guarded coco "$client" "${cl[@]}" scripts/flare_vision_coco.py coco128.zip --out "$out/coco" || rc=$?
echo "$rc" > "$out/coco.rc"
stopping
switch t2 t keep
switch t3 t keep
# 2. V: original store, the same clients, a second start for the pool.
switch v1 v original
measure "$out/v"
switch v2 v keep
# 3. Verdict (production stays V).
vr=0
py "$e/verdict.py" "$out" > "$out/verdict.line" || vr=$?
cat "$out/verdict.line"
[[ $vr == 0 || $vr == 3 ]]
decision=$(jq -er .decision "$out/verdict.json")
echo "$(date -u +%FT%TZ) verdict $decision"
