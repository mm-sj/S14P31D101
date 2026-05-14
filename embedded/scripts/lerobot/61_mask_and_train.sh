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
#   3. 생성된 dataset 의 total_frames + wrist 카메라 키 읽어 STEPS 계산 + env 변환에 활용.
#   4. _template_<mask|crop>ed_train.env 복사 + placeholder/batch/gpu 치환.
#      dataset wrist 키가 wrist_right 가 아니면(예: wrist_left) env 의 wrist_right 도 자동 치환.
#      wrist 카메라가 2개 이상(bimanual) 이거나 0개면 warn 만, 수동 조정 필요.
#   4c. training/lerobot_gpu/outputs/${TRAIN_JOB_NAME}/ 디렉토리가 있으면 체크포인트 유무 검사:
#       - 체크포인트(pretrained_model/training_state) 있음 → 보존하고 abort (TRAIN_RESUME=true 안내).
#       - 없음(실패한 이전 시도가 남긴 빈 껍데기) → 자동 삭제.
#   5. tmux new-session 으로 train_<dataset>_<mode> 백그라운드 학습 시작.
#      학습은 training/lerobot_gpu/ cwd 에서 실행되어 outputs 가 거기 저장됨 (한 곳 통일).
#      학습 성공 시 41_upload_selected.sh 가 5 epoch 단위로 hub push (예: 5 10 15 20 25 30).
#      ※ huggingface-cli login 사전 필요.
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
WRIST_KEYS=$(python3 -c "import json; info=json.load(open('$CACHE_DIR/meta/info.json')); print(' '.join(sorted({k.split('.')[-1] for k in info['features'] if k.startswith('observation.images.wrist')})))")
SPE=$(( (TOTAL + BATCH - 1) / BATCH ))
TS=$(( SPE * EPOCHS ))
echo "[step 3] TOTAL=$TOTAL WRIST=${WRIST_KEYS:-<none>} BATCH=$BATCH EPOCHS=$EPOCHS STEPS_PER_EPOCH=$SPE TRAIN_STEPS=$TS"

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

# template 은 wrist_right 기준. dataset 의 실제 wrist 키가 다르면 자동 치환.
NUM_WRIST=$(echo "$WRIST_KEYS" | wc -w)
if [[ "$NUM_WRIST" -eq 1 && "$WRIST_KEYS" != "wrist_right" ]]; then
    echo "[step 4b] auto-adjust env: wrist_right -> $WRIST_KEYS (dataset 실제 키)"
    sed -i "s|wrist_right|$WRIST_KEYS|g" "$ENV_FILE"
elif [[ "$NUM_WRIST" -gt 1 ]]; then
    echo "[warn] dataset 에 wrist 카메라가 $NUM_WRIST 개 ($WRIST_KEYS). bimanual env 수동 조정 필요"
elif [[ "$NUM_WRIST" -eq 0 ]]; then
    echo "[warn] dataset 에 wrist 카메라 없음. template 의 wrist_right 라인을 env 에서 수동 제거 필요"
fi

echo "[step 4] env file = $ENV_FILE"
grep -E "^(DATASET_REPO_ID|CUDA_VISIBLE_DEVICES_VALUE|EXPECTED_CAMERA_KEYS|TRAIN_BATCH_SIZE|STEPS_PER_EPOCH|TRAIN_STEPS|TRAIN_SAVE_FREQ)=" "$ENV_FILE"

# 이전 학습 시도가 남긴 outputs 디렉토리 정리. 체크포인트 있으면 보존하고 abort.
# 학습은 training/lerobot_gpu/ cwd 에서 실행되므로 outputs 도 거기 기준 경로.
TRAIN_OUTPUT_REL=$(grep '^TRAIN_OUTPUT_DIR=' "$ENV_FILE" | cut -d= -f2-)
OUTPUT_DIR="training/lerobot_gpu/$TRAIN_OUTPUT_REL"
if [[ -d "$OUTPUT_DIR" ]]; then
    if [[ -n "$(find "$OUTPUT_DIR" -name 'pretrained_model' -o -name 'training_state' 2>/dev/null | head -1)" ]]; then
        echo "[error] $OUTPUT_DIR 에 체크포인트가 있습니다. 자동 삭제 안 함." >&2
        echo "        보존 원치 않으면 사용자가 직접 'rm -rf $OUTPUT_DIR' 후 재실행." >&2
        echo "        이어서 학습하려면 env 의 TRAIN_RESUME=true 로 변경." >&2
        exit 1
    fi
    echo "[step 4c] $OUTPUT_DIR 가 비어있거나 체크포인트 없음 → 자동 정리"
    rm -rf "$OUTPUT_DIR"
fi

SESSION_NAME="train_${NAME}${SUFFIX}"
if tmux has-session -t "$SESSION_NAME" 2>/dev/null; then
    echo "[error] tmux session '$SESSION_NAME' already exists. kill it first: tmux kill-session -t $SESSION_NAME" >&2
    exit 1
fi

# 학습 후 자동 hub push: 5 epoch 단위로 EPOCHS 까지 (예: EPOCHS=30 → 5 10 15 20 25 30).
EP_LIST=$(seq 5 5 "$EPOCHS" | tr '\n' ' ' | sed 's/ $//')
[[ -z "$EP_LIST" ]] && EP_LIST="$EPOCHS"
echo "[step 5] tmux 명령: 30_train.sh (학습) → 성공 시 41_upload_selected.sh $EP_LIST 자동 push"

# ENV_FILE 절대경로 — tmux 안에서 cd 후 호출하므로.
ENV_FILE_ABS="$(readlink -f "$ENV_FILE")"

tmux new-session -d -s "$SESSION_NAME" \
    "cd training/lerobot_gpu && ./scripts/30_train.sh '$ENV_FILE_ABS' && ./scripts/41_upload_selected.sh '$ENV_FILE_ABS' $EP_LIST"

echo ""
echo "[done] tmux session '$SESSION_NAME' started on GPU $GPU"
echo "  tmux attach -t $SESSION_NAME    # 실시간 로그 (Ctrl+B D 로 detach)"
echo "  tmux ls                          # 세션 목록"
