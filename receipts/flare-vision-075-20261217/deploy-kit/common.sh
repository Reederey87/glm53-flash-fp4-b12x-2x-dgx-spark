# Deploy V (Flare a0df39ba + cap 512, vision core from window 1) and qualify it live; C stays the tested rollback.
source "$(dirname "${BASH_SOURCE[0]}")/../vision-075-20261217/common.sh"
e=local/vision-075-deploy-20261217
label=vision-075-deploy
client=local/vision-eval-20261215/w2/client
baseline=local/flare-075-cap-20261217/window1
tok=/home/nvidia/.cache/huggingface/hub/models--nvidia--GLM-5.3-Flash-FP4-Local/snapshots/76348ddb2be2e35e39ecfc00e75dc07703f4f3d5/tokenizer.json
# C's pooled mixed-overlap delivery-gap p99 from window1 cp0 and cp3 (6,118 contained gaps): the image interference baseline.
c_p99_s=0.5864722700207494
