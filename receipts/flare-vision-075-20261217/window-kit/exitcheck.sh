# Usage: bash exitcheck.sh RANK ACTION LOG_SLICE   (on that rank)
# The run's own native exit receipt is a clean exit: the supervisor prints it into this run's log slice and keeps it
# under local/ (systemd clears a oneshot unit's InvocationID when it exits). Prints the kept receipt's digest.
source "$(dirname "$0")/common.sh"
rank=$1 action=$2 log=$3
line=$(grep '"event": "native_exit"' "$log")
[[ $(wc -l <<< "$line") == 1 ]]
inv=$(jq -er --argjson r "$rank" --arg a "$action" \
 'select(.action==$a and .rank==$r and .native_returncode==0 and .forced_kill==false)|.invocation_id' <<< "$line")
[[ $inv =~ ^[0-9a-f]{32}$ ]]
f=local/native-exit-$action-rank$rank-$inv.json
[[ $(jq -cS . "$f") == "$(jq -cS . <<< "$line")" ]]
sha256sum "$f"
