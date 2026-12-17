# Usage: systemd-run --user --unit=vision-075-w1 -p TimeoutStopSec=1200 --working-directory=/home/nvidia/b12x-flare \
#          bash local/vision-075-20261217/run.sh EXPECTED_OWNER_INVOCATION [text|vision|both]
# One outage: stage both ranks, build the capped a0df39ba arm, export, restore C.
source "$(dirname "$0")/common.sh"
source "$d/stop.sh"
source "$d/start.sh"
expected_owner=$1 which=${2:-both}
[[ $expected_owner =~ ^[0-9a-f]{32}$ ]]
[[ $which == text || $which == vision || $which == both ]]
out=$d/switch
mkdir -p "$out"
masked=0 stopped=0
start_c() { # dispatch the owner, then collect evidence; a failure in either re-arms the watchdog and is reported
 local rc errexit=0 step=dispatch
 [[ $- == *e* ]] && errexit=1
 set +e
 (set -e; dispatch_owner); rc=$?
 if [[ $rc == 0 ]]; then step=check; (set -e; check_owner); rc=$?; fi
 if [[ $rc != 0 ]]; then
  # dispatch: the owner start failed (or the marker was not ours); check: the owner was started but evidence failed.
  # The watchdog never starts a failed owner and is inert under the marker; it supervises an
  # owner that systemd's own restart policy brings up later. Exit 78 stays terminal.
  echo "start_c $step rc=$rc at $(date -u +%FT%TZ): owner $(systemctl --user show "$owner" -p ActiveState -p SubState -p Result -p ExecMainStatus -p NRestarts | tr '\n' ' ')marker $([[ -e $marker ]] && cat "$marker" || echo absent); re-arming $watch.timer; operator check required"
  systemctl --user start "$watch.timer"
  echo "$watch.timer: $(systemctl --user show "$watch.timer" -p ActiveState -p Result | tr '\n' ' ')"
 fi
 if (( errexit )); then set -e; fi
 return "$rc"
}
restore_both() { # bounded retries: restore.sh is idempotent, and a transient ssh or unit-state failure must not leave C stopped
 local i r0 r1
 for i in 1 2 3; do
  r1=0; r0=0
  peer "bash $d/restore.sh 1" || r1=$?
  bash "$d/restore.sh" 0 || r0=$?
  if [[ $r0 == 0 && $r1 == 0 ]]; then return 0; fi
  echo "restore attempt $i failed r0=$r0 r1=$r1 at $(date -u +%FT%TZ)"
  if (( i < 3 )); then sleep 60; fi
 done
 return 1
}
recover() {
 rc=$?
 trap - EXIT
 set +e
 echo "window failed or ended early rc=$rc at $(date -u +%FT%TZ); restoring C"
 if [[ $stopped == 1 ]]; then
  systemctl --user stop b12x-flare-prepare@0.service
  peer 'systemctl --user stop b12x-flare-prepare@1.service'
  systemctl --user stop "$owner"
  [[ -e $marker ]] || echo "$label" > "$marker"
  if restore_both; then
   out=$d/switch-failback; mkdir -p "$out"
   start_c; f_rc=$?
   echo "failback start_c rc=$f_rc"
  else
   echo "RESTORE FAILED after 3 attempts: production left stopped under marker; manual recovery required"
  fi
 elif [[ $masked == 1 ]]; then
  [[ $(cat "$marker") == "$label" ]] && rm "$marker"
  systemctl --user start "$watch.timer"
 fi
 exit "$rc"
}
# Both backups are complete and live files still equal them, or nothing stops.
bash "$d/check.sh" 0
peer "bash $d/check.sh 1"
trap recover EXIT
stop_owner
peer "bash $d/stage.sh 1"
bash "$d/stage.sh" 0
bash "$d/build.sh"
case $which in
 text) bash "$d/export.sh" text;;
 vision) bash "$d/export.sh" vision;;
 both) bash "$d/export.sh" text; bash "$d/export.sh" vision;;
esac
restore_both
trap - EXIT
start_c
echo "vision-075 window 1 complete $(date -u +%FT%TZ)"
