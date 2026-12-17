# Usage: bash switch.sh LABEL vision|control fresh|keep|original EXPECTED_OWNER|-   (head)
# One production switch. vision: graceful stop of the expected owner. control (revert): a fenced hard stop, allowed
# only while this deployment's V is the installed production arm or the owner is already down, so an unhealthy V can
# always be reverted. Any failure after the stop fails back to C (control, original store) and starts it, with retries.
source "$(dirname "$0")/common.sh"
source "$d/stop.sh"
source "$d/start.sh"
name=$1 variant=$2 store=$3 expected_owner=$4
[[ $name =~ ^(deploy|vm|vr|revert)$ && $variant =~ ^(vision|control)$ ]]
label=vision-075-deploy-$name   # the maintenance marker identity of this deployment
[[ $expected_owner =~ ^[0-9a-f]{32}$ || ( $variant == control && $expected_owner == - ) ]]
exec 9>local/vision-075-deploy.lock
flock -n 9
(cd "$e" && sha256sum --quiet -c SHA256SUMS)
peer "cd $e && sha256sum --quiet -c SHA256SUMS && test -s store-id-1 && test -s preflight-1.json"
[[ -s $e/store-id-0 && -s $e/preflight-0.json && ! -e $e/manual ]]
out=$e/switch-$name-$(date -u +%s)
mkdir "$out"
ours='^vision-075-deploy-(deploy|vm|vr|revert|failback)$'
both() {
 local a b keys
 a=$(peer "bash $e/rank.sh 1 $1 $2 $3" | tail -1)
 b=$(bash "$e/rank.sh" 0 "$1" "$2" "$3" | tail -1)
 echo "$a"; echo "$b"
 keys='{arm, core, recipe}'
 if [[ $2 == vision ]]; then keys='{arm, core, recipe, decision, pin}'; fi
 local x y
 x=$(jq -ceS "$keys" <<<"$a") || return 1
 y=$(jq -ceS "$keys" <<<"$b") || return 1
 jq -e 'all(.[]; . != null and . != "")' <<<"$x" > /dev/null || return 1
 [[ $x == "$y" ]]
}
quiet() { # owner, watchdog, both ranks and both prepare units are down
 local u
 for u in "$owner" "$watch.timer" "$watch.service" b12x-flare@0.service b12x-flare-prepare@0.service; do
  s=$(systemctl --user show "$u" -p ActiveState --value) || return 1
  [[ $s =~ ^(inactive|failed)$ ]] || return 1
 done
 for u in b12x-flare@1.service b12x-flare-prepare@1.service; do
  s=$(peer "systemctl --user show $u -p ActiveState --value") || return 1
  [[ $s =~ ^(inactive|failed)$ ]] || return 1
 done
}
# Control only: the owner is down, or active as this deployment's V under the expected invocation.
authorized() {
 local state live arm
 state=$(systemctl --user show "$owner" -p ActiveState --value) || return 1
 case $state in
  inactive|failed) return 0;;
  active)
   live=$(jq -er .native_arm local/production-decision.json) || return 1
   arm=$(varm) || return 1
   [[ $live == "$arm" && $expected_owner != - && $(systemctl --user show "$owner" -p InvocationID --value) == "$expected_owner" ]];;
  *) return 1;;
 esac
}
# Take the marker if absent (no-clobber) or keep it if it is this deployment's; never overwrite a foreign one.
acquire() {
 (set -C; echo "$label" > "$marker") 2>/dev/null && return 0
 local m
 m=$(cat "$marker") || return 1
 if [[ ! $m =~ $ours ]]; then echo "foreign marker ($m): not stopping; manual recovery required" | tee "$e/manual"; return 1; fi
 echo "$label" > "$marker"
}
# Stop without requiring a healthy, idle owner. Every step is attempted; success means everything is down.
hard_stop() {
 acquire || return 1   # no stop without this deployment's marker
 # A revert re-checks its authorization at the moment of its first stop (the owner may have changed since the
 # fence); once this run has issued a stop it keeps the marker (a deactivating owner is its own doing).
 if [[ $variant == control && $name != failback && $stopped != 1 ]] && ! authorized; then rm -f "$marker"; return 1; fi
 masked=1
 systemctl --user stop "$watch.timer" "$watch.service" || true
 stopped=1
 systemctl --user stop "$owner" b12x-flare@0.service b12x-flare-prepare@0.service || true
 peer 'systemctl --user stop b12x-flare@1.service b12x-flare-prepare@1.service' || true
 quiet
}
memory() {
 py "$d/release.py" > "$out/release0.json" || true
 peer "~/.local/bin/uv run --offline --no-project --python /usr/bin/python3 python $d/release.py" > "$out/release1.json" || true
 py scripts/flare_production.py wait-memory --deadline 600
}
# Planned starts clear the owner's start-burst counter first. V's evidence is mandatory (a failure fails back to C);
# after a revert the owner start is what matters and C's evidence is advisory.
start_fresh() {
 systemctl --user reset-failed "$owner" 2>/dev/null || true
 dispatch_owner
 if [[ $variant == control ]]; then
  # A standalone subshell keeps errexit inside check_owner (on the left of || it would be off).
  systemctl --user start "$watch.timer" || true
  local cr=0
  set +e; (set -e; check_owner); cr=$?; set -e
  [[ $cr == 0 ]] || echo "C evidence incomplete (rc=$cr); the owner was started"
 else check_owner; fi
}
masked=0 stopped=0
recover() {
 rc=$?
 trap - EXIT
 trap '' TERM INT
 set +e
 echo "switch $label failed rc=$rc at $(date -u +%FT%TZ); failing back to C"
 if [[ $stopped == 1 ]]; then
  name=failback label=vision-075-deploy-failback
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
   peer "bash $e/rank.sh 1 failback control original" || r1=$?
   bash "$e/rank.sh" 0 failback control original || r0=$?
   if [[ $r0 == 0 && $r1 == 0 ]]; then ok=1; break; fi
   echo "failback restore attempt $i failed r0=$r0 r1=$r1"; sleep 60
  done
  if [[ $ok == 1 ]]; then
   out=$e/switch-failback-$(date -u +%s); mkdir -p "$out"
   memory
   f=1
   for i in 1 2; do
    [[ -e $marker ]] || echo "$label" > "$marker"
    systemctl --user reset-failed "$owner" 2>/dev/null
    (set -e; dispatch_owner); f=$?
    echo "failback dispatch attempt $i rc=$f"
    [[ $f == 0 ]] && break
    [[ $i == 2 ]] || { systemctl --user stop "$owner"; sleep 60; memory; }
   done
   if [[ $f == 0 ]]; then
    systemctl --user start "$watch.timer"
    (set -e; check_owner); cr=$?   # standalone: errexit stays on inside (recover runs under set +e)
    [[ $cr == 0 ]] || echo "failback evidence incomplete (rc=$cr); the owner was started"
   else
    systemctl --user start "$watch.timer"
    echo "FAILBACK START FAILED twice: owner $(systemctl --user show "$owner" -p ActiveState -p Result | tr '\n' ' '); manual recovery required" | tee "$e/manual"
   fi
  else
   echo "FAILBACK RESTORE FAILED: production left stopped under marker; manual recovery required" | tee "$e/manual"
  fi
 elif [[ $masked == 1 ]]; then
  [[ $(cat "$marker") =~ $ours ]] && rm "$marker"
  systemctl --user start "$watch.timer"
 fi
 exit "$rc"
}
if [[ $variant == control ]]; then
 # Fence: never stop a foreign maintenance operation or an owner that is not this deployment's V.
 # Explicit exits: a negated or ||-listed test would not trip errexit.
 [[ ! -e $marker || $(cat "$marker") =~ $ours ]] || exit 1
 for _ in $(seq 60); do
  state=$(systemctl --user show "$owner" -p ActiveState --value) || exit 1
  [[ $state =~ ^(activating|deactivating|reloading)$ ]] || break
  sleep 10
 done
 authorized || exit 1
fi
trap recover EXIT
if [[ $variant == control ]]; then
 hard_stop || { sleep 30; hard_stop; }
else
 stop_owner
fi
both "$name" "$variant" "$store" | tee "$out/stage.json"
memory
grep -E '^(MemFree|MemAvailable|Cached|AnonPages|SUnreclaim):' /proc/meminfo > "$out/prestart0"
peer "grep -E '^(MemFree|MemAvailable|Cached|AnonPages|SUnreclaim):' /proc/meminfo" > "$out/prestart1"
start_fresh
trap - EXIT
echo "switch $name $variant complete: owner $(cat "$out/new-id")"
