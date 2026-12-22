# P1-3 window 2: Flare v0.7.8 (4c89a8c9) + the ported cap patch, cap 512, serving V's vision core, A/B against production V.
set -euo pipefail
cd /home/nvidia/b12x-flare
umask 077
e=local/cap-078-20261222
owner=b12x-flare-production.service
watch=b12x-flare-production-watchdog
marker=local/production-maintenance
ours='^cap-078-(build|t1|t2|t3|v1|v2|v3|revert|adopt|failback)$'
# Control V: Flare a0df39ba + cap 512 (arm 1b719af9), vision core cdcf8001.
varm=1b719af9bda6960f2549c278b812c46b7a842b5578f1983a261d422eb0ed9cc3
vrev=a0df39ba0943e6fa75072600f3da433b0c1167f5
# Treatment T: v0.7.8, wire layout 13, with the ported cap patch (MANIFEST.json entry flare-078-mixed-prefill-cap).
trev=4c89a8c92da7b4f54bf927141b76bcf8487c9c3d
tpatch=patches/flare-078-mixed-prefill-cap.patch
core=cdcf80016270037c562cb6536db4c45f72633f5c66b38c6b1d581e3b6626c547
tok=/home/nvidia/.cache/huggingface/hub/models--nvidia--GLM-5.3-Flash-FP4-Local/snapshots/76348ddb2be2e35e39ecfc00e75dc07703f4f3d5/tokenizer.json
client=local/vision-eval-20261215/w2/client
# Every worker command has a deadline (local, then KILL); a remote command that can outlive its ssh carries its own
# remote timeout too (rank.sh), and the per-rank lock makes a retry wait for it.
peer() { timeout -k 10 "${PEER_LIMIT:-1200}" ssh -n -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=30 -o ServerAliveCountMax=3 nvidia@192.168.177.11 "cd $PWD && $1"; }
# Bounded, non-interactive copy to the worker: pscp DEST_DIR_OR_FILE (relative to the runtime) SRC...
pscp() { local d=$1; shift; timeout -k 5 300 scp -q -o BatchMode=yes -o ConnectTimeout=10 "$@" nvidia@192.168.177.11:"$PWD/$d"; }
# Bounded probe of the worker (guards and checks): a stuck ssh command cannot hold a guard.
peerq() { timeout -k 5 20 ssh -n -o BatchMode=yes -o ConnectTimeout=10 nvidia@192.168.177.11 "cd $PWD && $1"; }
mem_ok() { # MemFree >= 1.5 GiB on both hosts
 local q='awk "/^MemFree:/{print \$2}" /proc/meminfo' h w
 h=$(bash -c "$q") && w=$(peerq "$q") || return 1
 [[ $h -ge 1572864 && $w -ge 1572864 ]]
}
# Owner invocations this window found (V at the start) or started itself; run.sh acts on no other.
owned() { [[ -n $1 ]] && grep -qxF -- "$1" "$e/owned-ids" 2>/dev/null; }
uvp=(~/.local/bin/uv run --offline --no-project --python /usr/bin/python3 python)
py() { "${uvp[@]}" "$@"; }
idle() {
 curl -m 8 -fsS localhost:8001/metrics | awk '$1 ~ /^flare_(active_requests|http_inflight_requests|retiring_request_slots)$/ {n++; if ($2 != 0) bad=1} END{exit !(n==3 && !bad)}'
}
install_atomic() { # src dst
 local tmp="$2.stage-$$"
 mkdir -p "$(dirname "$2")"
 cp -p "$1" "$tmp"
 mv -fT "$tmp" "$2"
}
# The rank's backup (preflight) is complete and intact.
backup_ok() { (cd "$e" && sha256sum --quiet -c backup.sha256) && (cd "$e/before" && sha256sum --quiet -c ../snapshot.sha256); }
# The T arm built in this window; empty until build.sh has run on this rank.
tarm() { [[ -s $e/stock/artifact.json ]] && jq -er .arm "$e/stock/artifact.json"; }
# Start the owner and append the invocation this start created to each LEDGER file. Nothing is recorded when the start
# fails, or when the active invocation left the inactive state before this start began (someone else's start won).
start_owner() { # LEDGER...
 local t0 rc=0 k v id= st= since= f
 t0=$(py -c 'import time; print(time.monotonic_ns() // 1000)') || return 1
 systemctl --user start "$owner" || rc=$?
 [[ $rc == 0 ]] || return "$rc"
 while IFS='=' read -r k v; do
  case $k in InvocationID) id=$v;; ActiveState) st=$v;; InactiveExitTimestampMonotonic) since=$v;; esac
 done < <(systemctl --user show "$owner" -p InvocationID -p ActiveState -p InactiveExitTimestampMonotonic)
 if [[ ! $id =~ ^[0-9a-f]{32}$ || $st != active || ! $since =~ ^[0-9]+$ || $since -lt $t0 ]]; then
  echo "owner invocation ${id:-none} ($st, since $since < $t0?) is not this start's: not recorded"; return 1
 fi
 for f; do echo "$id" >> "$f"; done
}
# This rank's own copy of the accepted core: the one file in the core cache whose bytes are the accepted primary.
# accepted-core.json names the head's path; the worker's copy sits in its own export folder (rank 1 serves by model name).
core_file() {
 local want f h n=0 hit=
 want=$(jq -er .core_primary_sha256 local/accepted-core.json) || return 1
 for f in cores/models/*/*/model.safetensors; do
  h=$(sha256sum < "$f" | cut -c1-64)
  if [[ $h == "$want" ]]; then n=$((n + 1)); hit=$PWD/$f; fi
 done
 [[ $n == 1 ]] || { echo "expected one core file with the accepted primary bytes, found $n" >&2; return 1; }
 echo "$hit"
}
