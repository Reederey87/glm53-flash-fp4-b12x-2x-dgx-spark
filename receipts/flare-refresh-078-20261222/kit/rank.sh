# Usage: bash rank.sh RANK LABEL t|v fresh|keep|original [OBSERVED_KV_TOKENS]   (on that rank's host; rank stopped)
# Writes the arm's ledger block, decision and pin, and moves the prefix store. V's original store is moved aside once
# (the first fresh) and put back only by original; T never runs on it; nothing is ever copied between ranks.
# keep reuses only the store the same variant's last fresh made on this rank (recorded inode).
source "$(dirname "$0")/common.sh"
rank=$1 name=$2 variant=$3 store=$4 observed=${5:-}
[[ $rank =~ ^[01]$ && $variant =~ ^(t|v)$ && $store =~ ^(fresh|keep|original)$ && $observed =~ ^([1-9][0-9]*)?$ ]]
# One rank operation at a time on this host (a retried ssh never races the first attempt).
exec 8>"$e/rank-$rank.lock"
flock -w 900 8
for u in "b12x-flare@$rank.service" "b12x-flare-prepare@$rank.service" $([[ $rank == 0 ]] && echo "$owner"); do
 [[ $(systemctl --user show "$u" -p ActiveState --value) =~ ^(inactive|failed)$ ]]
done
[[ -s $e/store-id-$rank && -s $e/preflight-$rank.json ]]
(cd "$e" && sha256sum --quiet -c SHA256SUMS)
backup_ok
[[ $variant == v ]] || (cd native && sha256sum --quiet -c "../$e/stock.digest")
# The launcher's store is this directory, so the moves below are the moves that matter.
[[ $(py -c 'import sys; sys.path.insert(0, "scripts"); import flare_run as f; print(f.serving_recipe(f.load_recipe(f.RECIPE))["prefix_cache_disk"])') == "$PWD/prefix-cache" ]]
dir=$e/$name-$rank-$(date -u +%s)
mkdir "$dir"
cp -p --parents .env local/production-{decision,pin}.json "$dir/"
orig=$(cat "$e/store-id-$rank")
here() { stat -c '%d %i' prefix-cache; }
case $store in
 original)
  [[ $variant == v ]]
  if [[ -d $e/original-store ]]; then
   if [[ -d prefix-cache ]]; then mv -T prefix-cache "$dir/store"; fi
   mv -T "$e/original-store" prefix-cache
  fi
  [[ $(here) == "$orig" ]];;
 fresh)
  if [[ ! -e $e/original-store ]]; then
   [[ $(here) == "$orig" ]]
   mv -T prefix-cache "$e/original-store"
  else
   [[ $(here) != "$orig" ]]
   mv -T prefix-cache "$dir/store"
  fi
  mkdir prefix-cache
  here > "$e/$variant-store-$rank";;
 keep)   # never V's original store, and never a store the other variant (or nobody in this window) made
  [[ -d $e/original-store && $(here) != "$orig" && -s $e/$variant-store-$rank && $(here) == "$(cat "$e/$variant-store-$rank")" ]];;
esac
[[ -d prefix-cache && ! -L prefix-cache ]]
# A planned T start keeps 50 GiB beyond the launcher's 2x200G; a V restore never blocks on it (the launcher decides).
[[ $variant == v ]] || test "$(df --output=avail -k prefix-cache | tail -1)" -gt $((450 * 1024 * 1024))
if [[ $variant == t ]]; then want=$(tarm); else want=$varm; fi
py "$e/arm.py" "$rank" "$name" "$variant" ${observed:+"$observed"} > "$dir/pin.json"
py scripts/flare_production.py verify --rank "$rank" > "$dir/check.json"
jq -e --arg a "$want" '.native_arm==$a' "$dir/check.json" > /dev/null
jq -c . "$dir/pin.json"
