# Head only, production running: copy the vision export receipt, its recipe and its acceptance to the worker.
# These are cluster-wide (one core id, one recipe, the head's receipt), not rank-specific state. Resumable: a file
# already present with the same digest is kept; a different one stops the script. The acceptance goes last.
source "$(dirname "$0")/common.sh"
r=$(jq -er .export_receipt "$d/vision/accepted-core.json")
[[ $r == /home/nvidia/b12x-flare/local/export-rank0-*.json ]]
[[ $(sha256sum "$r" | cut -c1-64) == "$(jq -er .export_receipt_sha256 "$d/vision/accepted-core.json")" ]]
peer "mkdir -p $d/vision"
for f in "${r#/home/nvidia/b12x-flare/}" "$d/vision/recipe-flare-glm53.json" "$d/vision/accepted-core.json"; do
 want=$(sha256sum "$f" | cut -c1-64)
 have=$(peer "if [ -e $f ]; then sha256sum $f | cut -c1-64; else echo absent; fi")
 if [[ $have == absent ]]; then
  scp -q -o BatchMode=yes "$f" "nvidia@192.168.177.11:/home/nvidia/b12x-flare/$f.stage-$$"
  peer "mv -nT $f.stage-$$ $f && test ! -e $f.stage-$$"
  have=$(peer "sha256sum $f | cut -c1-64")
 fi
 [[ $have == "$want" ]]
done
echo distributed
