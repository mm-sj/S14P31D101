#!/usr/bin/env bash
# 61_mask_and_train.sh — mask/crop dataset 생성 + ACT 학습 자동화 wrapper.
#
# 사용:
#   ./scripts/lerobot/61_mask_and_train.sh <DATASET_REPO_ID> [BATCH=96] [EPOCHS=30] [GPU=0] [MODE=mask]
#
# 예:
#   ./scripts/lerobot/61_mask_and_train.sh ssafy-d101/buds_remove_o1 16 30 0
#   ./scripts/lerobot/61_mask_and_train.sh ssafy-d101/wm_remove_o1
#   ./scripts/lerobot/61_mask_and_train.sh ssafy-d101/foo 32 50 1 crop
#
# 동작:
#   1. DATASET 원본을 LeRobot 캐시에 다운로드 (이미 있으면 skip).
#   2. 60_make_processed_dataset.py --mode <MODE> --codec h264 로 _masked/_cropped dataset 생성.
#   3. 생성된 dataset 의 total_frames 읽어 STEPS_PER_EPOCH/TRAIN_STEPS/TRAIN_SAVE_FREQ 계산.
#   4. _template_<mask|crop>ed_train.env 복사 + placeholder/batch/gpu 치환.
#   5. tmux new-session 으로 train_<dataset>_<mode> 백그라운드 학습 시작.
#
# 사후 확인:
#   tmux ls
#   tmux attach -t train_<NAME>_<masked|cropped>    # Ctrl+B D 로 detach

set -euo pipefail

DATASET="${1:?usage: $0 <DATASET_REPO_ID> [BATCH=96] [EPOCHS=30] [GPU=0] [MODE=mask]}"
BATCH="${2:-96}"
EPOCHS="${3:-30}"
GPU="${4:-0}"
MODE="${5:-mask}"

if [[ "$MODE" != "mask" && "$MODE" != "crop" ]]; then
    echo "[error] MODE must be 'mask' or 'crop' (got '$MODE')" >&2
    exit 1
fi

NAME="$(basename "$DATASET")"
SUFFIX=$([[ "$MODE" == "mask" ]] && echo "_masked" || echo "_cropped")
DST_DATASET="${DATASET}${SUFFIX}"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

echo "[info] dataset = $DATASET"
echo "[info] dst     = $DST_DATASET"
echo "[info] mode    = $MODE"
echo "[info] batch   = $BATCH"
echo "[info] epochs  = $EPOCHS"
echo "[info] gpu     = $GPU"

echo "[step 1] downloading source dataset (skip if cached)"
python3 -c "from lerobot.datasets.lerobot_dataset import LeRobotDataset; LeRobotDataset('$DATASET')"

echo "[step 2] $MODE processing -> $DST_DATASET"
"./scripts/lerobot/60_make_processed_dataset.py" \
    --src "$DATASET" \
    --dst "$DST_DATASET" \
    --mode "$MODE" \
    --codec h264

CACHE_DIR="$HOME/.cache/huggingface/lerobot/$DST_DATASET"
TOTAL=$(python3 -c "import json; print(json.load(open('$CACHE_DIR/meta/info.json'))['total_frames'])")
SPE=$(( (TOTAL + BATCH - 1) / BATCH ))
TS=$(( SPE * EPOCHS ))
echo "[step 3] TOTAL=$TOTAL BATCH=$BATCH EPOCHS=$EPOCHS STEPS_PER_EPOCH=$SPE TRAIN_STEPS=$TS"

TEMPLATE="training/lerobot_gpu/configs/_template_${MODE}ed_train.env"
ENV_FILE="training/lerobot_gpu/configs/${NAME}${SUFFIX}_train.env"

if [[ ! -f "$TEMPLATE" ]]; then
    echo "[error] template not found: $TEMPLATE" >&2
    exit 1
fi
if [[ -f "$ENV_FILE" ]]; then
    echo "[warn] $ENV_FILE already exists, overwriting"
fi

cp "$TEMPLATE" "$ENV_FILE"
sed -i \
    -e "s|<NEW>|$NAME|g" \
    -e "s|STEPS_PER_EPOCH=<CALC>|STEPS_PER_EPOCH=$SPE|" \
    -e "s|TRAIN_STEPS=<CALC>|TRAIN_STEPS=$TS|" \
    -e "s|TRAIN_SAVE_FREQ=<CALC>|TRAIN_SAVE_FREQ=$SPE|" \
    -e "s|TRAIN_BATCH_SIZE=96|TRAIN_BATCH_SIZE=$BATCH|" \
    -e "s|CUDA_VISIBLE_DEVICES_VALUE=0|CUDA_VISIBLE_DEVICES_VALUE=$GPU|" \
    "$ENV_FILE"

echo "[step 4] env file = $ENV_FILE"
grep -E "^(DATASET_REPO_ID|CUDA_VISIBLE_DEVICES_VALUE|TRAIN_BATCH_SIZE|STEPS_PER_EPOCH|TRAIN_STEPS|TRAIN_SAVE_FREQ)=" "$ENV_FILE"

SESSION_NAME="train_${NAME}${SUFFIX}"
if tmux has-session -t "$SESSION_NAME" 2>/dev/null; then
    echo "[error] tmux session '$SESSION_NAME' already exists. kill it first: tmux kill-session -t $SESSION_NAME" >&2
    exit 1
fi

tmux new-session -d -s "$SESSION_NAME" \
    "./training/lerobot_gpu/scripts/30_train.sh $ENV_FILE"

echo ""
echo "[done] tmux session '$SESSION_NAME' started on GPU $GPU"
echo "  tmux attach -t $SESSION_NAME    # 실시간 로그 (Ctrl+B D 로 detach)"
echo "  tmux ls                          # 세션 목록"
