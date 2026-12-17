set -euo pipefail
cd /home/nvidia/b12x-flare
umask 077
d=local/vision-075-20261217
owner=b12x-flare-production.service
watch=b12x-flare-production-watchdog
marker=local/production-maintenance
label=vision-075-w1
control=f754cd21a98d110ef0fac06e5957938acb2eb5a0ad14653747652c588a21b551
stack_dir=upstream/stack-075
# Flare a0df39ba plus the v0.7.5 decode-aware prefill cap: the serving arm (V) and the exporter's checkpoint transport.
rev=a0df39ba0943e6fa75072600f3da433b0c1167f5
cap_patch=patches/stack-075/flare-mixed-prefill-cap.patch
cap_sha=0714e51279fad1b7e18ab31789039975ea16e540000a316a547902203ad87029
upy=/home/nvidia/.local/share/uv/python/cpython-3.12.14-linux-aarch64-gnu/bin/python3
dropin=$HOME/.config/systemd/user/b12x-flare-prepare@.service.d/vision-075-timeout.conf
# Kit files staged for the export window (kit commit in $d/kit). Restored or removed afterwards.
kit_files="scripts/flare_candidate.py scripts/flare_provenance.py scripts/flare_run.py scripts/flare_refresh_stack.py recipes/flare-075/uv.lock patches/MANIFEST.json patches/stack-075/flare-roce-load-programs-954.patch patches/stack-075/recipes-glm53-vision-a16.patch patches/stack-075/flare-mixed-prefill-cap.patch"
snap_files=".env local/production-pin.json local/production-decision.json local/accepted-core.json recipes/flare-glm53.json patches/MANIFEST.json scripts/flare_candidate.py scripts/flare_provenance.py scripts/flare_run.py"
declare -A pin=([flare]=a0df39ba0943e6fa75072600f3da433b0c1167f5 [hyperflare-recipes]=ba5776820a0dca643d7e05670f39bd5b9db4b3a6 [flashinfer]=2a609f33da9d1704204503b8eb5a30cceb9d9133)
peer() { ssh -n -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=30 -o ServerAliveCountMax=3 nvidia@192.168.177.11 "cd $PWD && $1"; }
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
# The rank's backup is complete and intact: preflight's receipt (written last) binds snapshot.sha256 and both presence lists.
backup_ok() { (cd "$d" && sha256sum --quiet -c backup.sha256) && (cd "$d/before" && sha256sum --quiet -c ../snapshot.sha256); }
# The serving arm built in this window; empty until build.sh has run.
varm() { [[ -s $d/capped/artifact.json ]] && jq -er .arm "$d/capped/artifact.json"; }
