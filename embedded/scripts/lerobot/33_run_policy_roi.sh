#!/usr/bin/env bash
# 33_run_policy_roi.sh — 32_run_policy.sh wrapper with ROI inference monkey-patch.
#
# S14P31D101-368 Phase 4. ROI dataset 으로 학습된 ACT 모델 추론용.
#
# 사용:
#   ./scripts/lerobot/33_run_policy_roi.sh <profile or eval_env>
#
# 동작:
#   1. LEROBOT_ROI_ENABLE / LEROBOT_CAM_MODE / LEROBOT_ROI_FRONT_KEYS env export
#   2. 32_run_policy.sh 위임
#   3. record_with_safety[_local].py 가 main 에서 apply_roi_patch() 호출
#      (env-gated, ENABLE 안 켜면 no-op)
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

echo "[roi-wrapper] LEROBOT_ROI_ENABLE=$LEROBOT_ROI_ENABLE"
echo "[roi-wrapper] LEROBOT_CAM_MODE=$LEROBOT_CAM_MODE"
echo "[roi-wrapper] LEROBOT_ROI_FRONT_KEYS=$LEROBOT_ROI_FRONT_KEYS"
echo "[roi-wrapper] delegating to 32_run_policy.sh"
echo ""

exec "$ROOT_DIR/scripts/lerobot/32_run_policy.sh" "$@"
