# Usage: bash guard.sh PID OWNER_INVOCATION OUTFILE   (head)
# Every 2 s: MemFree on both hosts, halt file, owner identity and health. On any stop rule or its own failure it writes
# $e/halt and stops PID, so the client never runs unguarded.
source "$(dirname "$0")/common.sh"
pid=$1 id=$2 log=$3
stop() { kill -TERM "$pid" 2>/dev/null || true; echo "$1" >> "$e/halt" || true; echo "$1" || true; }  # kill first; logging cannot block it
trap 'rc=$?; [[ $rc == 0 ]] || stop "guard aborted rc=$rc"' EXIT
q='awk "/^MemFree:/{f=\$2} /^MemAvailable:/{a=\$2} END{print f, a}" /proc/meminfo'
while kill -0 "$pid" 2>/dev/null; do
 [[ ! -e $e/halt ]] || { stop "halt file present"; exit 1; }
 h=$(bash -c "$q")
 wk=$(peerq "$q") || { stop "worker unreachable"; exit 1; }
 echo "$(date +%s.%N) $h $wk" >> "$log"
 if [[ ${h%% *} -lt 1572864 || ${wk%% *} -lt 1572864 ]]; then stop "MemFree stop rule: head $h worker $wk"; exit 1; fi
 [[ $(systemctl --user show "$owner" -p InvocationID --value) == "$id" ]] || { stop "owner restarted"; exit 1; }
 curl -m 5 -fsS localhost:8001/health | jq -e '.status=="ok"' > /dev/null || { stop "health failed"; exit 1; }
 sleep 2
done
