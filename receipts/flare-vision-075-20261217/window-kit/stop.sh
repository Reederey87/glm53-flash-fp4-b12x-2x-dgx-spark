stop_owner() {
    [[ ! -e $marker ]]
    [[ $(systemctl --user show "$owner" -p InvocationID --value) == "$expected_owner" ]]
    [[ $(systemctl --user show "$owner" -p SubState --value) == exited ]]
    systemctl --user is-active --quiet "$watch.timer"
    systemctl --user is-active --quiet b12x-flare-tailscale.service
    systemctl --user is-active --quiet b12x-flare@0.service
    peer 'systemctl --user is-active --quiet b12x-flare@1.service'
    idle
    id0=$(systemctl --user show b12x-flare@0.service -p InvocationID --value)
    id1=$(peer 'systemctl --user show b12x-flare@1.service -p InvocationID --value')
    [[ $id0 =~ ^[0-9a-f]{32}$ && $id1 =~ ^[0-9a-f]{32}$ ]]
    (set -C; echo "$label" >"$marker")
    masked=1
    systemctl --user stop "$watch.timer"
    for i in {1..35}; do
        [[ $(systemctl --user show "$watch.service" -p ActiveState --value) == inactive ]] && break
        sleep 1
    done
    [[ $(systemctl --user show "$watch.service" -p ActiveState --value) == inactive ]]
    idle
    idle
    date -u +%FT%TZ >"$out/stop-time"
    stopped=1
    systemctl --user stop "$owner"
    [[ $(systemctl --user show b12x-flare@0.service -p ActiveState --value) == inactive ]]
    [[ $(peer 'systemctl --user show b12x-flare@1.service -p ActiveState --value') == inactive ]]
    cp "local/native-exit-serve-rank0-$id0.json" "$out/exit0.json"
    jq -e '.native_returncode==0 and .forced_kill==false' "$out/exit0.json"
    # The worker's receipt stays on the worker; the head keeps its digest.
    peer "jq -e '.native_returncode==0 and .forced_kill==false' local/native-exit-serve-rank1-$id1.json > /dev/null && sha256sum local/native-exit-serve-rank1-$id1.json" >"$out/exit1.sha256"
    echo "both ranks stopped"
    py scripts/flare_release_file_cache.py
    peer '~/.local/bin/uv run --offline --no-project --python /usr/bin/python3 python scripts/flare_release_file_cache.py'
    py scripts/flare_production.py wait-memory --deadline 600
}
