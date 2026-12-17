# dispatch_owner holds only the essential steps between the marker check and the owner start;
# check_owner collects evidence afterwards and never decides whether the owner is started.
dispatch_owner() {
    [[ $(cat "$marker") == "$label" ]]
    date -u +%FT%TZ >"$out/start-time" || true
    rm "$marker"
    systemctl --user start "$owner"
}
check_owner() {
    id=$(systemctl --user show "$owner" -p InvocationID --value)
    echo "$id" >"$out/new-id"
    journalctl --user -u "$owner" --since "$(cat "$out/start-time")" --no-pager >"$out/owner.log" || true
    systemctl --user show "$owner" -p InvocationID -p ActiveState -p Result -p NRestarts
    systemctl --user start "$watch.timer"
    systemctl --user is-active --quiet "$watch.timer"
    systemctl --user is-active --quiet b12x-flare-tailscale.service
    curl --max-time 8 -fsS localhost:8001/health | jq -ce 'select(.status=="ok")'
    curl --max-time 8 -fsS localhost:8001/metrics | grep -E '^flare_(total_kv_tokens|total_kv_pages|kv_page_tokens|active_requests) ' | tee "$out/pool.txt"
    jq -ce '[.[]|{name,passed}]|select(length==7 and all(.[];.passed==true))' "local/production-smoke-$id.json" | tee "$out/smoke-checks.json"
    [[ $(systemctl --user show "$owner" -p NRestarts --value) == 0 ]]
}
