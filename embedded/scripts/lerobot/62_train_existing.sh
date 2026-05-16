#!/usr/bin/env bash
# 62_train_existing.sh — 이미 가공된 dataset (예: *_roi) 을 그대로 ACT 학습.
# 61_mask_and_train.sh 와 동일 흐름이지만 step 2 (60_make_processed_dataset.py 호출)을 생략.
#
# 사용:
#   ./scripts/lerobot/62_train_existing.sh <DATASET_REPO_ID> [BATCH=16] [EPOCHS=50] [GPU=0] [TEMPLATE=masked]
#
# 예 (S14P31D101-368 Phase 3 ablation):
#   ./scripts/lerobot/62_train_existing.sh ssafy-d101/buds_left_lab1to4_roi 16 50 0
#
# 동작:
#   1. dataset hub 다운로드 (이미 있으면 skip)
#   2. dataset 카메라/state/action 분석 (61 동일)
#   3. STEPS_PER_EPOCH / TRAIN_STEPS 계산
#   4. _template_<TEMPLATE>ed_train.env 복사 + placeholder 치환 (DATASET_REPO_ID 명시 치환)
#   5. tmux session 으로 30_train.sh + 41_upload_selected.sh 실행
#
# 차이점 vs 61:
#   - step 2 (마스킹 처리) 생략 — 이미 가공된 dataset 그대로 학습
#   - DATASET_REPO_ID 를 인자로 받은 값 그대로 사용 (suffix 추가 없음)
#   - 사용자가 미리 dataset hub push 해두어야 함 (자기 전 push 패턴)

set -euo pipefail

DATASET="${1:?usage: $0 <DATASET_REPO_ID> [BATCH=16] [EPOCHS=50] [GPU=0] [TEMPLATE=masked]}"
BATCH="${2:-16}"
EPOCHS="${3:-50}"
GPU="${4:-0}"
TEMPLATE_NAME="${5:-masked}"

if [[ "$TEMPLATE_NAME" != "masked" && "$TEMPLATE_NAME" != "cropped" ]]; then
    echo "[error] TEMPLATE must be 'masked' or 'cropped' (got '$TEMPLATE_NAME')" >&2
    exit 1
fi

NAME="$(basename "$DATASET")"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

echo "[info] dataset = $DATASET (assumed pre-processed)"
echo "[info] batch=$BATCH epochs=$EPOCHS gpu=$GPU template=$TEMPLATE_NAME"

echo "[step 1] downloading dataset (skip if cached)"
python3 -c "from lerobot.datasets.lerobot_dataset import LeRobotDataset; LeRobotDataset('$DATASET')"

SRC_CACHE="$HOME/.cache/huggingface/lerobot/$DATASET"
CAMS_INFO=$(python3 - <<PYEOF
import json
info = json.load(open("$SRC_CACHE/meta/info.json"))
cams = sorted(k for k in info['features'] if k.startswith('observation.images.'))
front = [c for c in cams if 'front' in c.split('.')[-1].lower()]
wrist = [c for c in cams if 'wrist' in c.split('.')[-1].lower()]
short = [c.split('.')[-1] for c in cams]
print(' '.join(front))
print(' '.join(wrist))
print(' '.join(cams))
print(' '.join(short))
print(info['features']['observation.state']['shape'][0])
print(info['features']['action']['shape'][0])
PYEOF
)
FRONT_FULL=$(echo "$CAMS_INFO" | sed -n '1p')
WRIST_FULL=$(echo "$CAMS_INFO" | sed -n '2p')
ALL_FULL=$(echo "$CAMS_INFO" | sed -n '3p')
SHORT_NAMES=$(echo "$CAMS_INFO" | sed -n '4p')
STATE_DIM=$(echo "$CAMS_INFO" | sed -n '5p')
ACTION_DIM=$(echo "$CAMS_INFO" | sed -n '6p')
echo "[info] cameras = $SHORT_NAMES (front=[$FRONT_FULL], wrist=[$WRIST_FULL])"
echo "[info] state_dim=$STATE_DIM action_dim=$ACTION_DIM"

TOTAL=$(python3 -c "import json; print(json.load(open('$SRC_CACHE/meta/info.json'))['total_frames'])")
SPE=$(( (TOTAL + BATCH - 1) / BATCH ))
TS=$(( SPE * EPOCHS ))
echo "[step 3] TOTAL=$TOTAL BATCH=$BATCH EPOCHS=$EPOCHS STEPS_PER_EPOCH=$SPE TRAIN_STEPS=$TS"

TEMPLATE="embedded/training/lerobot_gpu/configs/_template_${TEMPLATE_NAME}_train.env"
ENV_FILE="embedded/training/lerobot_gpu/configs/${NAME}_train.env"

if [[ ! -f "$TEMPLATE" ]]; then
    echo "[error] template not found: $TEMPLATE" >&2
    exit 1
fi
if [[ -f "$ENV_FILE" ]]; then
    echo "[warn] $ENV_FILE already exists, overwriting"
fi

cp "$TEMPLATE" "$ENV_FILE"
# <NEW> placeholder 는 dataset 식별자 (NAME 그대로 사용 — _roi suffix 포함).
sed -i \
    -e "s|<NEW>|$NAME|g" \
    -e "s|STEPS_PER_EPOCH=<CALC>|STEPS_PER_EPOCH=$SPE|" \
    -e "s|TRAIN_STEPS=<CALC>|TRAIN_STEPS=$TS|" \
    -e "s|TRAIN_SAVE_FREQ=<CALC>|TRAIN_SAVE_FREQ=$SPE|" \
    -e "s|TRAIN_BATCH_SIZE=96|TRAIN_BATCH_SIZE=$BATCH|" \
    -e "s|CUDA_VISIBLE_DEVICES_VALUE=0|CUDA_VISIBLE_DEVICES_VALUE=$GPU|" \
    -e "s|_b96_|_b${BATCH}_|g" \
    -e "s|_ep30_|_ep${EPOCHS}_|g" \
    "$ENV_FILE"

# DATASET_REPO_ID 를 인자 값으로 명시 치환 (template 의 derived 값 무시).
sed -i "s|^DATASET_REPO_ID=.*|DATASET_REPO_ID=$DATASET|" "$ENV_FILE"

# 카메라 구조 분기 (61과 동일 로직).
IS_SINGLE_ARM=false
if [[ "$SHORT_NAMES" == "front wrist_left" || "$SHORT_NAMES" == "front wrist_right" ]]; then
    IS_SINGLE_ARM=true
fi

if [[ "$IS_SINGLE_ARM" == "true" ]]; then
    WRIST_SHORT=$(echo "$WRIST_FULL" | sed 's|observation\.images\.||')
    if [[ "$WRIST_SHORT" != "wrist_right" ]]; then
        echo "[step 4b] single-arm: wrist_right -> $WRIST_SHORT 자동 치환"
        sed -i "s|wrist_right|$WRIST_SHORT|g" "$ENV_FILE"
    else
        echo "[step 4b] single-arm: template 그대로 (wrist_right)"
    fi
else
    NEW_PIF=$(python3 - <<PYEOF
import json
info = json.load(open("$SRC_CACHE/meta/info.json"))
feats = {"observation.state": {"type": "STATE", "shape": [$STATE_DIM]}}
for cam in "$ALL_FULL".split():
    H, W, C = info['features'][cam]['shape']
    feats[cam] = {"type": "VISUAL", "shape": [C, H, W]}
print(json.dumps(feats, separators=(',', ':')))
PYEOF
)
    python3 - "$ENV_FILE" "$NEW_PIF" "$SHORT_NAMES" <<'PYEOF'
import sys
env_file, new_pif, short_names = sys.argv[1], sys.argv[2], sys.argv[3]
lines = open(env_file).read().splitlines()
out = []
for ln in lines:
    if ln.startswith('POLICY_INPUT_FEATURES='):
        out.append("POLICY_INPUT_FEATURES='" + new_pif + "'")
    elif ln.startswith('EXPECTED_CAMERA_KEYS='):
        out.append('EXPECTED_CAMERA_KEYS="' + short_names + '"')
    else:
        out.append(ln)
open(env_file, 'w').write('\n'.join(out) + '\n')
PYEOF
    echo "[step 4b] multi-cam ($SHORT_NAMES): POLICY_INPUT_FEATURES / EXPECTED_CAMERA_KEYS 동적 재작성"
fi

echo "[step 4] env file = $ENV_FILE"
grep -E "^(DATASET_REPO_ID|CUDA_VISIBLE_DEVICES_VALUE|EXPECTED_CAMERA_KEYS|TRAIN_BATCH_SIZE|STEPS_PER_EPOCH|TRAIN_STEPS|TRAIN_SAVE_FREQ)=" "$ENV_FILE"

# 이전 학습 outputs 정리 (61 동일).
TRAIN_OUTPUT_REL=$(grep '^TRAIN_OUTPUT_DIR=' "$ENV_FILE" | cut -d= -f2-)
OUTPUT_DIR="embedded/training/lerobot_gpu/$TRAIN_OUTPUT_REL"
if [[ -d "$OUTPUT_DIR" ]]; then
    if [[ -n "$(find "$OUTPUT_DIR" -name 'pretrained_model' -o -name 'training_state' 2>/dev/null | head -1)" ]]; then
        echo "[error] $OUTPUT_DIR 에 체크포인트가 있습니다. 자동 삭제 안 함." >&2
        echo "        보존 원치 않으면 사용자가 직접 'rm -rf $OUTPUT_DIR' 후 재실행." >&2
        echo "        이어서 학습하려면 env 의 TRAIN_RESUME=true 로 변경." >&2
        exit 1
    fi
    echo "[step 4c] $OUTPUT_DIR 비어있음 → 자동 정리"
    rm -rf "$OUTPUT_DIR"
fi

SESSION_NAME="train_${NAME}"
if tmux has-session -t "$SESSION_NAME" 2>/dev/null; then
    echo "[error] tmux session '$SESSION_NAME' already exists. kill it first: tmux kill-session -t $SESSION_NAME" >&2
    exit 1
fi

EP_LIST=$(seq 5 5 "$EPOCHS" | tr '\n' ' ' | sed 's/ $//')
[[ -z "$EP_LIST" ]] && EP_LIST="$EPOCHS"
echo "[step 5] tmux 명령: 30_train.sh (학습) → 성공 시 41_upload_selected.sh $EP_LIST"

ENV_FILE_ABS="$(readlink -f "$ENV_FILE")"

tmux new-session -d -s "$SESSION_NAME" \
    "cd embedded/training/lerobot_gpu && ./scripts/30_train.sh '$ENV_FILE_ABS' && ./scripts/41_upload_selected.sh '$ENV_FILE_ABS' $EP_LIST"

echo ""
echo "[done] tmux session '$SESSION_NAME' started on GPU $GPU"
echo "  tmux attach -t $SESSION_NAME    # Ctrl+B D 로 detach"
echo "  tmux ls"
