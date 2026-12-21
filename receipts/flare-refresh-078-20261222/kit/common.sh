# P1-3 window: stock Flare v0.7.8 (4c89a8c9, cap off) serving V's vision core (council D2), A/B against production V.
set -euo pipefail
cd /home/nvidia/b12x-flare
umask 077
e=local/refresh-078-20261222
owner=b12x-flare-production.service
watch=b12x-flare-production-watchdog
marker=local/production-maintenance
ours='^refresh-078-(build|t1|t2|t3|v1|v2|v3|revert|adopt|failback)$'
# Control V: Flare a0df39ba + cap 512 (arm 1b719af9), vision core cdcf8001.
varm=1b719af9bda6960f2549c278b812c46b7a842b5578f1983a261d422eb0ed9cc3
vrev=a0df39ba0943e6fa75072600f3da433b0c1167f5
# Treatment T: stock v0.7.8, wire layout 13, no cap patch.
trev=4c89a8c92da7b4f54bf927141b76bcf8487c9c3d
core=cdcf80016270037c562cb6536db4c45f72633f5c66b38c6b1d581e3b6626c547
tok=/home/nvidia/.cache/huggingface/hub/models--nvidia--GLM-5.3-Flash-FP4-Local/snapshots/76348ddb2be2e35e39ecfc00e75dc07703f4f3d5/tokenizer.json
client=local/vision-eval-20261215/w2/client
peer() { ssh -n -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=30 -o ServerAliveCountMax=3 nvidia@192.168.177.11 "cd $PWD && $1"; }
# Bounded probe of the worker (guards and checks): a stuck ssh command cannot hold a guard.
peerq() { timeout 20 ssh -n -o BatchMode=yes -o ConnectTimeout=10 nvidia@192.168.177.11 "cd $PWD && $1"; }
mem_ok() { # MemFree >= 1.5 GiB on both hosts
 local q='awk "/^MemFree:/{print \$2}" /proc/meminfo' h w
 h=$(bash -c "$q") && w=$(peerq "$q") || return 1
 [[ $h -ge 1572864 && $w -ge 1572864 ]]
}
# Owner invocations this window found (V at the start) or started itself; run.sh acts on no other.
owned() { [[ -n $1 ]] && grep -qxF -- "$1" "$e/owned-ids" 2>/dev/null; }
py() { ~/.local/bin/uv run --offline --no-project --python /usr/bin/python3 python "$@"; }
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
