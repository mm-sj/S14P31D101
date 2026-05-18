#!/usr/bin/env bash
# 33_run_policy_roi.sh — 32_run_policy.sh wrapper with ROI inference monkey-patch.
#
# S14P31D101-368 Phase 4. ROI dataset 으로 학습된 ACT 모델 추론용.
#
# 사용:
#   ./scripts/lerobot/33_run_policy_roi.sh <profile or eval_env>
#
# 동작:
#   1. LEROBOT_ROI_ENABLE=true 환경변수 export
#   2. PYTHONSTARTUP 으로 apply_roi_patch 자동 적용
#   3. 32_run_policy.sh 위임
#
# 비교 환경:
#   [모델 A 원본]  ./scripts/lerobot/32_run_policy.sh  buds_remove_o1  # ROI 안 함
#   [모델 B ROI ]  ./scripts/lerobot/33_run_policy_roi.sh  lab1to4_roi  # ROI 적용

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"

export LEROBOT_ROI_ENABLE="${LEROBOT_ROI_ENABLE:-true}"
export LEROBOT_ROI_FRONT_KEYS="${LEROBOT_ROI_FRONT_KEYS:-front,left_front}"
# S14P31D101-368 Phase E: 카메라 처리 모드 선택 (default = roi-center).
# 옵션: roi-center / roi-half-left / roi-half-right
export LEROBOT_CAM_MODE="${LEROBOT_CAM_MODE:-roi-center}"

PATCH_FILE="$ROOT_DIR/scripts/lerobot/runtime/apply_roi_patch.py"
if [[ ! -f "$PATCH_FILE" ]]; then
    echo "[error] apply_roi_patch.py 못 찾음: $PATCH_FILE" >&2
    exit 1
fi

STARTUP_FILE="$(mktemp --suffix=.py)"
trap 'rm -f "$STARTUP_FILE"' EXIT
cat > "$STARTUP_FILE" <<EOF
import sys
sys.path.insert(0, '$ROOT_DIR/scripts/lerobot/runtime')
from apply_roi_patch import apply_roi_patch
apply_roi_patch()
EOF

export PYTHONSTARTUP="$STARTUP_FILE"

echo "[roi-wrapper] LEROBOT_ROI_ENABLE=$LEROBOT_ROI_ENABLE"
echo "[roi-wrapper] LEROBOT_ROI_FRONT_KEYS=$LEROBOT_ROI_FRONT_KEYS"
echo "[roi-wrapper] delegating to 32_run_policy.sh"
echo ""

exec "$ROOT_DIR/scripts/lerobot/32_run_policy.sh" "$@"
