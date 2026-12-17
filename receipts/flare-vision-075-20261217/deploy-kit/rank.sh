# Usage: bash rank.sh RANK LABEL vision|control fresh|keep|original   (on that rank's host; rank stopped)
source "$(dirname "$0")/common.sh"
rank=$1 name=$2 variant=$3 store=$4
[[ $variant =~ ^(vision|control)$ && $store =~ ^(fresh|keep|original)$ ]]
for u in "b12x-flare@$rank.service" "b12x-flare-prepare@$rank.service" $([[ $rank == 0 ]] && echo "$owner"); do
 [[ $(systemctl --user show "$u" -p ActiveState --value) =~ ^(inactive|failed)$ ]]
done
[[ -s $e/store-id-$rank && -s $e/preflight-$rank.json ]]
(cd "$e" && sha256sum --quiet -c SHA256SUMS)
[[ $variant == control ]] || (cd "$d" && sha256sum --quiet -c SHA256SUMS)
backup_ok
dir=$e/$name-$rank-$(date -u +%s)
mkdir "$dir"
cp -p --parents .env local/production-{decision,pin}.json local/accepted-core.json recipes/flare-glm53.json patches/MANIFEST.json "$dir/"
if [[ $variant == control ]]; then
 for f in $(cat "$d/before/snap-present.txt"); do
  case $f in .env|local/production-pin.json|local/production-decision.json) ;; *) install_atomic "$d/before/$f" "$f";; esac
 done
 for f in $kit_files; do grep -qxF "$f" "$d/before/present.txt" || rm -f "$f"; done
 rmdir recipes/flare-075 patches/stack-075 2>/dev/null || true
 sha256sum --quiet -c "$d/tracked.sha256"
else
 for f in $kit_files; do install_atomic "$d/kit/$f" "$f"; done
 install_atomic "$d/vision/recipe-flare-glm53.json" recipes/flare-glm53.json
 install_atomic "$d/vision/accepted-core.json" local/accepted-core.json
fi
orig=$(cat "$e/store-id-$rank")
case $store in
 original)
  if [[ -d $e/original-store ]]; then
   if [[ -d prefix-cache ]]; then mv -T prefix-cache "$dir/store"; fi
   mv -T "$e/original-store" prefix-cache
  fi
  [[ $(stat -c '%d %i' prefix-cache) == "$orig" ]];;
 fresh)
  if [[ ! -e $e/original-store ]]; then
   [[ $(stat -c '%d %i' prefix-cache) == "$orig" ]]
   mv -T prefix-cache "$e/original-store"
  else
   mv -T prefix-cache "$dir/store"
  fi
  mkdir prefix-cache;;
 keep)
  [[ -d $e/original-store && $(stat -c '%d %i' prefix-cache) != "$orig" ]];;
esac
[[ -d prefix-cache && ! -L prefix-cache ]]
# Planned V starts keep 50 GiB beyond the launcher's 2x200G; a C restore never blocks on it (the launcher decides).
[[ $variant == control ]] || test "$(df --output=avail -k prefix-cache | tail -1)" -gt $((450 * 1024 * 1024))
if [[ $variant == control ]]; then want=$control; else want=$(varm); fi
py "$e/pin.py" "$rank" "$name" "$variant" > "$dir/pin.json"
py scripts/flare_production.py verify --rank "$rank" > "$dir/check.json"
jq -e --arg a "$want" '.native_arm==$a' "$dir/check.json" > /dev/null
jq -c . "$dir/pin.json"
