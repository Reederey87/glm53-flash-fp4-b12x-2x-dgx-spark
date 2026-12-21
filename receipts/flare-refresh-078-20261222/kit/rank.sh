# Usage: bash rank.sh RANK LABEL t|v fresh|keep|original [OBSERVED_KV_TOKENS]   (on that rank's host; rank stopped)
# Writes the arm's ledger block, decision and pin, and moves the prefix store. The original store is moved aside
# once (fresh) and put back only by original; nothing is ever copied between ranks.
source "$(dirname "$0")/common.sh"
rank=$1 name=$2 variant=$3 store=$4 observed=${5:-}
[[ $variant =~ ^(t|v)$ && $store =~ ^(fresh|keep|original)$ && $observed =~ ^([1-9][0-9]*)?$ ]]
for u in "b12x-flare@$rank.service" "b12x-flare-prepare@$rank.service" $([[ $rank == 0 ]] && echo "$owner"); do
 [[ $(systemctl --user show "$u" -p ActiveState --value) =~ ^(inactive|failed)$ ]]
done
[[ -s $e/store-id-$rank && -s $e/preflight-$rank.json ]]
(cd "$e" && sha256sum --quiet -c SHA256SUMS)
backup_ok
[[ $variant == v ]] || (cd native && sha256sum --quiet -c "../$e/stock.digest")
dir=$e/$name-$rank-$(date -u +%s)
mkdir "$dir"
cp -p --parents .env local/production-{decision,pin}.json "$dir/"
orig=$(cat "$e/store-id-$rank")
case $store in
 original)
  [[ $variant == v ]]
  if [[ -d $e/original-store ]]; then
   if [[ -d prefix-cache ]]; then mv -T prefix-cache "$dir/store"; fi
   mv -T "$e/original-store" prefix-cache
  fi
  [[ $(stat -c '%d %i' prefix-cache) == "$orig" ]];;
 fresh)
  [[ $variant == t ]]
  if [[ ! -e $e/original-store ]]; then
   [[ $(stat -c '%d %i' prefix-cache) == "$orig" ]]
   mv -T prefix-cache "$e/original-store"
  else
   mv -T prefix-cache "$dir/store"
  fi
  mkdir prefix-cache;;
 keep)   # T never runs on V's original store; V keeps only the original
  if [[ $variant == t ]]; then [[ -d $e/original-store && $(stat -c '%d %i' prefix-cache) != "$orig" ]]
  else [[ $(stat -c '%d %i' prefix-cache) == "$orig" ]]; fi;;
esac
[[ -d prefix-cache && ! -L prefix-cache ]]
# A planned T start keeps 50 GiB beyond the launcher's 2x200G; a V restore never blocks on it (the launcher decides).
[[ $variant == v ]] || test "$(df --output=avail -k prefix-cache | tail -1)" -gt $((450 * 1024 * 1024))
if [[ $variant == t ]]; then want=$(tarm); else want=$varm; fi
py "$e/arm.py" "$rank" "$name" "$variant" ${observed:+"$observed"} > "$dir/pin.json"
py scripts/flare_production.py verify --rank "$rank" > "$dir/check.json"
jq -e --arg a "$want" '.native_arm==$a' "$dir/check.json" > /dev/null
jq -c . "$dir/pin.json"
