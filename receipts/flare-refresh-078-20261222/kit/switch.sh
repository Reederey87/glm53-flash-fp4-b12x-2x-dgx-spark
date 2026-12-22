# Usage: bash switch.sh LABEL t|v fresh|keep|original EXPECTED_OWNER|- [OBSERVED_KV_TOKENS]   (head)
# One fenced production switch. It stops only an owner that is down, or active as this window's T or V under the
# expected invocation or one this switch started itself (inside run.sh it must also be one the window owns); the
# check is repeated immediately before every stop, failback included. A planned switch of a healthy owner first waits
# up to 10 min for in-flight requests. Any failure after the stop fails back to V (original store) and starts it,
# with retries; an unverified result writes $e/manual and automation waits for a person. Every step has a deadline.
# Legal: t1 t fresh | t2 t keep | t3 t keep | v1 v fresh | v2 v keep | v3 v original | revert v original |
#        adopt t fresh OBSERVED (OBSERVED = the verdict's observed_kv_tokens; adopt needs the owner's go recorded in
#        $e/live/owner-go.json as {"date": "YYYY-MM-DD", "words": "..."}).
source "$(dirname "$0")/common.sh"
name=$1 variant=$2 store=$3 expected_owner=$4 observed=${5:-}
case "$name $variant $store" in
 "t1 t fresh"|"t2 t keep"|"t3 t keep"|"v1 v fresh"|"v2 v keep"|"v3 v original"|"revert v original"|"adopt t fresh") ;;
 *) echo "illegal switch: $name $variant $store"; exit 1;;
esac
[[ $expected_owner =~ ^[0-9a-f]{32}$ || $expected_owner == - ]]
[[ -z $observed || $observed =~ ^[1-9][0-9]*$ ]]   # a plain positive integer, as rank.sh and arm.py require
if [[ $name == adopt ]]; then
 # The adopt baseline is the verdict's, never a free number; a REVIEW adopt carries its inconclusive gates.
 jq -e --argjson o "${observed:-0}" '.observed_kv_tokens==$o and (.decision=="ADOPT-READY" or (.decision=="REVIEW" and (.inconclusive|length)>0))' "$e/live/verdict.json" > /dev/null
 jq -e '(.date|type=="string" and test("^[0-9]{4}-[0-9]{2}-[0-9]{2}$")) and (.words|type=="string" and test("\\S"))' "$e/live/owner-go.json" > /dev/null
else
 [[ -z $observed ]]
fi
label=refresh-078-$name
exec 9>local/refresh-078.lock
flock -n 9
(cd "$e" && sha256sum --quiet -c SHA256SUMS)
peer "cd $e && sha256sum --quiet -c SHA256SUMS && test -s store-id-1 && test -s preflight-1.json"
[[ -s $e/store-id-0 && -s $e/preflight-0.json && ! -e $e/manual ]]
out=$e/switch-$name-$(date -u +%s)
mkdir "$out"
startfile=$out/started-id   # the invocations this switch started (failback included)
if [[ $name == adopt ]]; then
 # The same adopt record on both ranks: the verdict's decision and inconclusive gates, its digest and the owner's go.
 jq -n --slurpfile v "$e/live/verdict.json" --slurpfile g "$e/live/owner-go.json" --arg s "$(sha256sum < "$e/live/verdict.json" | cut -c1-64)" \
  '{decision: $v[0].decision, inconclusive: $v[0].inconclusive, observed_kv_tokens: $v[0].observed_kv_tokens, verdict_sha256: $s, owner_go: $g[0]}' > "$e/adopt.json"
 # The record arm.py will assert after the stop is checked now, before anything stops.
 jq -e --argjson o "$observed" '.observed_kv_tokens==$o and (.owner_go.words|test("\\S"))
  and (.decision=="ADOPT-READY" or (.decision=="REVIEW" and (.inconclusive|length)>0))' "$e/adopt.json" > /dev/null
 pscp "$e/adopt.json" "$e/adopt.json"
 [[ $(peerq "sha256sum < $e/adopt.json") == "$(sha256sum < "$e/adopt.json")" ]]
fi
both() { # LABEL VARIANT STORE [OBSERVED]: worker first, then head; both must agree on arm, core, recipe, decision, pin
 local a b x y
 a=$(peer "timeout -k 30 1140 bash $e/rank.sh 1 $1 $2 $3 ${4:-}" | tail -1)
 b=$(timeout -k 30 1140 bash "$e/rank.sh" 0 "$1" "$2" "$3" ${4:+"$4"} | tail -1)
 echo "$a"; echo "$b"
 x=$(jq -ceS '{arm, core, recipe, decision, pin}' <<<"$a") || return 1
 y=$(jq -ceS '{arm, core, recipe, decision, pin}' <<<"$b") || return 1
 jq -e 'all(.[]; . != null and . != "")' <<<"$x" > /dev/null || return 1
 [[ $x == "$y" ]]
}
quiet() { # owner, watchdog, both ranks and both prepare units are down
 local u s
 for u in "$owner" "$watch.timer" "$watch.service" b12x-flare@0.service b12x-flare-prepare@0.service; do
  s=$(systemctl --user show "$u" -p ActiveState --value) || return 1
  [[ $s =~ ^(inactive|failed)$ ]] || return 1
 done
 for u in b12x-flare@1.service b12x-flare-prepare@1.service; do
  s=$(peer "systemctl --user show $u -p ActiveState --value") || return 1
  [[ $s =~ ^(inactive|failed)$ ]] || return 1
 done
}
# The owner is down, or active as this window's T or V under the expected invocation or one this switch started.
authorized() {
 local state live t cur
 state=$(systemctl --user show "$owner" -p ActiveState --value) || return 1
 case $state in
  inactive|failed) return 0;;
  active)
   live=$(jq -er .native_arm local/production-decision.json) || return 1
   t=$(tarm 2>/dev/null) || t=none
   [[ $live == "$varm" || $live == "$t" ]] || return 1
   cur=$(systemctl --user show "$owner" -p InvocationID --value)
   [[ $cur =~ ^[0-9a-f]{32}$ ]] || return 1
   [[ ($expected_owner != - && $cur == "$expected_owner") ]] || grep -qxF -- "$cur" "$startfile" 2>/dev/null || return 1
   # Inside the window run, only an invocation the window found or started.
   [[ ${REFRESH_078_RUN:-} != 1 ]] || owned "$cur";;
  *) return 1;;
 esac
}
# Take the marker if absent (no-clobber) or relabel it if it is this window's; never overwrite a foreign one.
acquire() {
 (set -C; echo "$label" > "$marker") 2>/dev/null && return 0
 local m
 m=$(cat "$marker") || return 1
 if [[ ! $m =~ $ours ]]; then echo "foreign marker ($m): not stopping; manual recovery required" | tee "$e/manual"; return 1; fi
 echo "$label" > "$marker"
}
wait_idle() { # up to 10 min for in-flight requests to finish; then stop anyway (logged)
 local i
 for i in $(seq 120); do idle && return 0; sleep 5; done
 echo "$(date -u +%FT%TZ) not idle after 10 min; stopping with requests in flight" | tee -a "$out/not-idle"
}
unfence() { [[ $(cat "$marker" 2>/dev/null) == "$label" ]] && rm -f "$marker"; return 0; }
hard_stop() {
 acquire || return 1
 if ! authorized; then
  unfence; echo "not authorized: owner is not down and not this window's arm under $expected_owner or this switch's start"; return 1
 fi
 masked=1
 systemctl --user stop "$watch.timer" "$watch.service" || true
 # Drain only a planned switch of a healthy owner; recovery never waits.
 if [[ $label != refresh-078-failback && $name != revert && $(systemctl --user show "$owner" -p ActiveState --value) == active ]] \
    && curl -m 8 -fsS localhost:8001/health | jq -e '.status=="ok"' > /dev/null 2>&1; then wait_idle; fi
 # Again immediately before the stop: the owner may have changed during the drain.
 if ! authorized; then unfence; echo "owner changed before the stop; not stopping it"; return 1; fi
 stopped=1
 date -u +%FT%TZ > "$out/stop-time"
 systemctl --user stop "$owner" b12x-flare@0.service b12x-flare-prepare@0.service || true
 peer 'systemctl --user stop b12x-flare@1.service b12x-flare-prepare@1.service' || true
 quiet
}
memory() {
 timeout -k 10 300 "${uvp[@]}" "$e/release.py" > "$out/release0.json" || true
 PEER_LIMIT=300 peer "~/.local/bin/uv run --offline --no-project --python /usr/bin/python3 python $e/release.py" > "$out/release1.json" || true
 timeout -k 10 700 "${uvp[@]}" scripts/flare_production.py wait-memory --deadline 600
}
dispatch_owner() {
 [[ $(cat "$marker") == "$label" ]]
 date -u +%FT%TZ > "$out/start-time"
 rm "$marker"
 systemctl --user reset-failed "$owner" 2>/dev/null || true
 # Only the invocation this start created is recorded (and so may be acted on later).
 start_owner "$e/owned-ids" "$startfile"
}
check_owner() { # VARIANT: evidence after a start; the owner is already started
 local id n
 id=$(systemctl --user show "$owner" -p InvocationID --value)
 echo "$id" > "$out/new-id"
 [[ $id == $(tail -1 "$startfile") ]]
 journalctl --user -u "$owner" --since "$(cat "$out/start-time")" --no-pager > "$out/owner.log" || true
 [[ $(systemctl --user show "$owner" -p ActiveState --value) == active && $(systemctl --user show "$owner" -p SubState --value) == exited ]]
 systemctl --user start "$watch.timer"
 curl -m 8 -fsS localhost:8001/health | jq -e '.status=="ok"' > /dev/null
 curl -m 8 -fsS localhost:8001/v1/models | jq -e '.data[0].id=="nvidia/GLM-5.3-Flash-FP4-Local" and .data[0].flare.input_modalities==["text","image"]' > /dev/null
 curl -m 8 -fsS localhost:8001/metrics | grep -E '^flare_(total_kv_tokens|total_kv_pages|kv_page_tokens) ' > "$out/pool.txt"
 n=7; [[ $1 == v ]] || n=8   # T's decision serves images: the startup smoke adds the image check
 jq -e --argjson n "$n" 'length==$n and all(.[]; .passed==true)' "local/production-smoke-$id.json" > /dev/null
 cp "local/production-smoke-$id.json" "$out/smoke.json"
 timeout -k 10 120 "${uvp[@]}" "$e/verify.py" 0 "$1" > "$out/identity0.json"
 peer "~/.local/bin/uv run --offline --no-project --python /usr/bin/python3 python $e/verify.py 1 $1" > "$out/identity1.json"
 [[ $(systemctl --user show "$owner" -p NRestarts --value) == 0 ]]
}
masked=0 stopped=0
recover() {
 rc=$?
 trap - EXIT
 trap '' TERM INT
 set +e
 echo "switch $label failed rc=$rc at $(date -u +%FT%TZ); failing back to V"
 if [[ $stopped == 1 ]]; then
  label=refresh-078-failback
  stop_ok=0
  for i in 1 2 3; do
   if hard_stop; then stop_ok=1; break; fi
   [[ -e $e/manual ]] && break   # a foreign marker: never touch its owner's state
   echo "hard stop attempt $i incomplete"; sleep 30
  done
  if [[ $stop_ok != 1 ]] || ! quiet; then
   echo "FAILBACK ABORTED: no fenced stop of every unit after 3 attempts; files untouched; manual recovery required" | tee -a "$e/manual"
   exit "$rc"
  fi
  ok=0
  for i in 1 2 3; do
   r1=0; r0=0
   # A timed-out attempt may still hold the rank lock: the retry waits for it, then works from the state it left.
   peer "timeout -k 30 1140 bash $e/rank.sh 1 failback v original" || r1=$?
   timeout -k 30 1140 bash "$e/rank.sh" 0 failback v original || r0=$?
   if [[ $r0 == 0 && $r1 == 0 ]]; then ok=1; break; fi
   echo "failback restore attempt $i failed r0=$r0 r1=$r1"; sleep 60
  done
  if [[ $ok == 1 ]]; then
   out=$e/switch-failback-$(date -u +%s); mkdir -p "$out"
   memory || echo "failback memory wait incomplete; the owner waits for memory itself"
   f=1
   for i in 1 2; do
    [[ -e $marker ]] || echo "$label" > "$marker"
    (set -e; dispatch_owner); f=$?
    echo "failback dispatch attempt $i rc=$f"
    [[ $f == 0 ]] && break
    [[ $i == 2 ]] || { hard_stop || break; sleep 60; memory; }
   done
   systemctl --user start "$watch.timer"
   if [[ $f == 0 ]]; then
    (set -e; check_owner v); cr=$?   # standalone: errexit stays on inside (recover runs under set +e)
    [[ $cr == 0 ]] || echo "FAILBACK EVIDENCE INCOMPLETE (rc=$cr): the owner was started but V is not verified; manual check required" | tee "$e/manual"
   else
    echo "FAILBACK START FAILED twice: owner $(systemctl --user show "$owner" -p ActiveState -p Result | tr '\n' ' '); manual recovery required" | tee "$e/manual"
   fi
  else
   echo "FAILBACK RESTORE FAILED: production left stopped under marker; manual recovery required" | tee "$e/manual"
  fi
 elif [[ $masked == 1 ]]; then
  [[ -e $marker && $(cat "$marker") =~ $ours ]] && rm "$marker"
  systemctl --user start "$watch.timer"
 fi
 exit "$rc"
}
# Fence before anything changes: wait out a transition, then require authorization.
[[ ! -e $marker || $(cat "$marker") =~ $ours ]] || exit 1
for _ in $(seq 60); do
 state=$(systemctl --user show "$owner" -p ActiveState --value) || exit 1
  [[ $state =~ ^(activating|deactivating|reloading)$ ]] || break
 sleep 10
done
authorized || exit 1
trap recover EXIT
hard_stop || { sleep 30; hard_stop; }
both "$name" "$variant" "$store" "$observed" | tee "$out/stage.json"
memory
grep -E '^(MemFree|MemAvailable|Cached|AnonPages|SUnreclaim):' /proc/meminfo > "$out/prestart0"
peer "grep -E '^(MemFree|MemAvailable|Cached|AnonPages|SUnreclaim):' /proc/meminfo" > "$out/prestart1"
dispatch_owner
check_owner "$variant"
trap - EXIT
echo "switch $name $variant complete: owner $(cat "$out/new-id")"
