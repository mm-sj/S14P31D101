#!/usr/bin/env bash
# run_policy_pick.sh — 추론 모드 + eval profile 선택용 interactive wrapper.
#
# 사용:
#   ./scripts/lerobot/run_policy_pick.sh
#   (interactive: 카메라 처리 모드 선택 후 32_run_policy.sh 또는 33_run_policy_roi.sh 위임)
#
# 32 (raw) vs 33 (ROI 적용) 어떤 wrapper 부를지 자동 결정.
#
# S14P31D101-368 Phase E.

set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

echo "=== 카메라 처리 모드 ==="
echo "  1) raw             (처리 없음 — 원본 모델용)"
echo "  2) roi-center      (매트 중앙 4:3 — 현재 학습된 lab1to4_roi 모델용)"
echo "  3) roi-half-left   (사용자 왼팔 task — 카메라 오른쪽 + CW + letterbox)"
echo "  4) roi-half-right  (사용자 오른팔 task — 카메라 왼쪽 + CCW + letterbox)"
echo ""
echo "  ⚠️ 왼팔/오른팔 = 사용자 기준 (카메라 시점과 좌우 반대)"
read -rp "모드 선택 [1-4]: " mode_choice

case "$mode_choice" in
    1)
        echo "→ 32_run_policy.sh (ROI 비활성) 위임"
        exec "$ROOT/scripts/lerobot/32_run_policy.sh" "$@"
        ;;
    2)
        echo "→ 33_run_policy_roi.sh (LEROBOT_CAM_MODE=roi-center)"
        LEROBOT_CAM_MODE=roi-center \
            exec "$ROOT/scripts/lerobot/33_run_policy_roi.sh" "$@"
        ;;
    3)
        echo "→ 33_run_policy_roi.sh (LEROBOT_CAM_MODE=roi-half-left)"
        LEROBOT_CAM_MODE=roi-half-left \
            exec "$ROOT/scripts/lerobot/33_run_policy_roi.sh" "$@"
        ;;
    4)
        echo "→ 33_run_policy_roi.sh (LEROBOT_CAM_MODE=roi-half-right)"
        LEROBOT_CAM_MODE=roi-half-right \
            exec "$ROOT/scripts/lerobot/33_run_policy_roi.sh" "$@"
        ;;
    *)
        echo "[error] 잘못된 선택" >&2
        exit 1
        ;;
esac
