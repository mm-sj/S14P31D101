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
#      이어서 dataset meta/info.json 에서 카메라 키 / state dim / action dim 추출.
#   2. 60_make_processed_dataset.py --mode <MODE> --codec h264 --mask-keys <front 카메라들> 호출.
#      front 카메라 자동 감지 (이름에 'front' 포함된 키 — single arm '...front', bimanual 'left_front' 등).
#   3. 생성된 dataset 의 total_frames 읽어 STEPS 계산.
#   4. _template_<mask|crop>ed_train.env 복사 + placeholder/batch/gpu 치환.
#      추가로 TRAIN_OUTPUT_DIR/TRAIN_JOB_NAME/POLICY_REPO_ID 안의 `_b96_` → `_b<BATCH>_`,
#      `_ep30_` → `_ep<EPOCHS>_` 자동 치환해 실제 인자와 라벨 일치.
#      카메라 구조에 따라 분기:
#        - single arm (front + wrist_left|wrist_right): wrist_right 자동 치환만.
#        - 그 외 (bimanual / multi-front): POLICY_INPUT_FEATURES, EXPECTED_CAMERA_KEYS 라인을
#          dataset 의 실제 카메라 셋 + state dim 으로 동적 재작성.
#   4c. training/lerobot_gpu/outputs/${TRAIN_JOB_NAME}/ 디렉토리가 있으면 체크포인트 유무 검사:
#       - 체크포인트(pretrained_model/training_state) 있음 → 보존하고 abort (TRAIN_RESUME=true 안내).
#       - 없음(실패한 이전 시도가 남긴 빈 껍데기) → 자동 삭제.
#   4d. 마스킹/크롭된 dataset 자체를 27_push_dataset_to_hub.sh 로 hub 에 background push.
#       학습과 병렬 진행, push 실패해도 학습은 계속. 로그: /tmp/dataset_push_<name>_<mode>.log.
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

# dataset 카메라 / state / action 구조 분석 → bimanual 케이스도 자동 처리.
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

if [[ -z "$FRONT_FULL" ]]; then
    echo "[error] dataset 에 *front* 패턴 카메라 키 없음. wrapper 가 어디에 mask 적용할지 결정 못함." >&2
    exit 1
fi

echo "[step 2] $MODE processing -> $DST_DATASET  (mask 대상: $FRONT_FULL)"
"./scripts/lerobot/60_make_processed_dataset.py" \
    --src "$DATASET" \
    --dst "$DST_DATASET" \
    --mode "$MODE" \
    --codec h264 \
    --mask-keys $FRONT_FULL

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
    -e "s|_b96_|_b${BATCH}_|g" \
    -e "s|_ep30_|_ep${EPOCHS}_|g" \
    "$ENV_FILE"

# 카메라 구조 분류:
#  - single arm: SHORT_NAMES == "front wrist_left" 또는 "front wrist_right" → template 그대로 + wrist 치환
#  - 그 외 (bimanual / multi-front 등): POLICY_INPUT_FEATURES / EXPECTED_CAMERA_KEYS / state shape 동적 재작성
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
    # bimanual / multi-front: env 라인 동적 재작성.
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
    # POLICY_INPUT_FEATURES 라인 통째 교체 (single quotes 안의 JSON).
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

# _masked / _cropped dataset 자체를 hub 에 background push (학습과 병렬). 실패해도 학습은 계속.
PUSH_LOG="/tmp/dataset_push_${NAME}${SUFFIX}.log"
echo "[step 4d] dataset hub push (background) → $DST_DATASET"
echo "          push log: $PUSH_LOG"
nohup bash -c "DATASET_REPO_ID='$DST_DATASET' '$ROOT/scripts/lerobot/27_push_dataset_to_hub.sh'" > "$PUSH_LOG" 2>&1 &
PUSH_PID=$!
echo "          push pid: $PUSH_PID"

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
echo "  tmux attach -t $SESSION_NAME    # 학습 실시간 로그 (Ctrl+B D 로 detach)"
echo "  tmux ls                          # 세션 목록"
echo "  tail -f $PUSH_LOG                # dataset hub push 진행/결과"
