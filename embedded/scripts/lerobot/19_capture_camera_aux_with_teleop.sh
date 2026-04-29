#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
REQUESTED_SIDE="right"

cd "$ROOT_DIR"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --side)
      REQUESTED_SIDE="${2:-}"
      shift 2
      ;;
    *)
      echo "usage: ./scripts/lerobot/19_capture_camera_aux_with_teleop.sh [--side <left|right>]"
      exit 2
      ;;
  esac
done

# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/lib/common_env.sh"
SELECTED_SIDE="$(normalize_side_input "$REQUESTED_SIDE")"
OUTPUT_PATH="$ROOT_DIR/config/lerobot/follower_${SELECTED_SIDE}_camera_aux_pose.json"

echo "============================================================"
echo " camera_aux pose capture with teleop"
echo "============================================================"
echo "side        : $SELECTED_SIDE"
echo "output      : $OUTPUT_PATH"
echo
echo "사용법:"
echo "  1. teleop 화면/preview를 보면서 ${SELECTED_SIDE} follower를 원하는 보조 카메라 자세로 맞춥니다."
echo "  2. 원하는 자세가 됐으면 이 터미널에서 s 를 누릅니다."
echo "  3. 같은 teleop 프로세스가 follower encoder 값을 저장합니다."
echo "  4. 저장 후 leader/follower를 rest 자세로 되돌려 다음 teleop 시작 스냅을 막습니다."
echo
echo "주의: 다른 터미널에서 같은 arm을 동시에 열지 않습니다."
echo "============================================================"
echo

TRIGGER_FILE="$(mktemp)"
DONE_FILE="$(mktemp)"
rm -f "$TRIGGER_FILE" "$DONE_FILE"
TELEOP_PID=""

cleanup() {
  rm -f "$TRIGGER_FILE" "$DONE_FILE"
  if [[ -n "$TELEOP_PID" ]] && kill -0 "$TELEOP_PID" 2>/dev/null; then
    kill "$TELEOP_PID" 2>/dev/null || true
    wait "$TELEOP_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

ARM_SIDE="$SELECTED_SIDE" \
TELEOP_ENABLE_CAMERAS=true \
SO101_CAPTURE_FOLLOWER_POSE_ON_EXIT="$OUTPUT_PATH" \
SO101_CAPTURE_FOLLOWER_POSE_TRIGGER="$TRIGGER_FILE" \
SO101_CAPTURE_FOLLOWER_POSE_DONE="$DONE_FILE" \
"$ROOT_DIR/scripts/lerobot/10_run_teleop.sh" &
TELEOP_PID=$!

echo
echo "[capture] teleop 실행 중입니다."
echo "[capture] 저장하려면 s, 취소하려면 q 를 누르세요."

while kill -0 "$TELEOP_PID" 2>/dev/null; do
  if IFS= read -r -s -n 1 -t 0.2 key; then
    case "$key" in
      s|S)
        echo
        echo "[capture] s 입력 감지. 현재 follower pose 저장 요청..."
        : > "$TRIGGER_FILE"
        for _ in $(seq 1 50); do
          if [[ -f "$DONE_FILE" ]]; then
            echo "[capture] 저장 완료: $OUTPUT_PATH"
            kill "$TELEOP_PID" 2>/dev/null || true
            wait "$TELEOP_PID" 2>/dev/null || true
            TELEOP_PID=""
            if [[ "${CAMERA_AUX_RESET_AFTER_CAPTURE:-true}" == "true" ]]; then
              echo "[capture] ${SELECTED_SIDE} arm을 rest 자세로 되돌립니다."
              "$ROOT_DIR/scripts/lerobot/14_rest_test.sh" --side "$SELECTED_SIDE" park || \
                echo "[warn] rest 복귀 실패. 필요하면 직접 실행하세요: ./scripts/lerobot/14_rest_test.sh --side $SELECTED_SIDE park"
            fi
            exit 0
          fi
          sleep 0.1
        done
        echo "[capture] 저장 완료 신호를 받지 못했습니다. teleop 로그를 확인하세요."
        exit 1
        ;;
      q|Q)
        echo
        echo "[capture] 취소합니다."
        exit 130
        ;;
    esac
  fi
done

wait "$TELEOP_PID"
