# Usage: bash stage.sh RANK   (owner stopped, marker set)
source "$(dirname "$0")/common.sh"
rank=$1
[[ $rank != 0 || $(cat "$marker") == "$label" ]]
[[ $(systemctl --user show "b12x-flare@$rank.service" -p ActiveState --value) =~ ^(inactive|failed)$ ]]
(cd "$d" && sha256sum --quiet -c SHA256SUMS)
for f in $kit_files; do install_atomic "$d/kit/$f" "$f"; done
(cd "$d/kit" && sha256sum $kit_files) | sha256sum --quiet -c -
source scripts/flare_env.sh
stack="$PWD/$stack_dir"
if [[ ! -e $stack_dir ]]; then
 mkdir "$stack_dir"
 for r in flare flashinfer hyperflare-recipes; do
  git clone -q --no-checkout "$d/bundles/$r.bundle" "$stack_dir/$r"
  git -C "$stack_dir/$r" -c advice.detachedHead=false checkout -q --detach "${pin[$r]}"
  [[ $(git -C "$stack_dir/$r" rev-parse HEAD) == "${pin[$r]}" ]]
 done
 py scripts/flare_refresh_stack.py pin "$stack" > "$d/stack-pin-$rank.json"
 (cd "$stack/hyperflare-recipes" && ~/.local/bin/uv sync --locked --extra test --python "$upy") > "$d/stack-sync-$rank.log" 2>&1
fi
py scripts/flare_refresh_stack.py verify "$stack" > "$d/stack-verify-$rank.json"
# The one overlay fix must find its exact pinned source.
jq -r '.patches[]|select(.status=="export-fix" and .flare_revision=="'"${pin[flare]}"'")|"\(.source_sha256)  '"$stack_dir"'/flare/\(.source)"' patches/MANIFEST.json | sha256sum --quiet -c
jq -r '.patches[]|select(.path=="patches/stack-075/recipes-glm53-vision-a16.patch")|"\(.source_sha256)  '"$stack_dir"'/hyperflare-recipes/hyperflare_recipes/recipes/glm53/vision.py"' patches/MANIFEST.json | sha256sum --quiet -c
git -C "$stack/flare" status --porcelain | tee "$d/stack-dirty-$rank.txt"
if [[ $rank == 0 ]]; then
 (cd "$stack/flare" && CUDA_VISIBLE_DEVICES= timeout 1200 ~/.local/bin/uv run --project ../hyperflare-recipes --offline --no-sync python -m pytest -q -p no:cacheprovider tests/components/test_vision_state.py) > "$d/stack-tests-0.log" 2>&1
 (cd "$stack/hyperflare-recipes" && CUDA_VISIBLE_DEVICES= timeout 1200 ~/.local/bin/uv run --offline --no-sync python -m pytest -q -p no:cacheprovider tests/recipes/test_glm53_vision.py) >> "$d/stack-tests-0.log" 2>&1
 bash "$d/fixtests.sh" >> "$d/stack-tests-0.log" 2>&1
fi
mkdir -p "$(dirname "$dropin")"
printf '[Service]\nTimeoutStartSec=10800\n' > "$dropin.stage-$$" && mv -fT "$dropin.stage-$$" "$dropin"
systemctl --user daemon-reload
[[ $(systemctl --user show b12x-flare-prepare@0.service -p TimeoutStartUSec --value) == 3h ]]
echo "rank $rank staged"
