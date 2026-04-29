#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TELEOP_ENV="$ROOT_DIR/config/lerobot/teleop.env"
DEFAULT_CALIBRATION_DIR="$ROOT_DIR/calibration/lerobot/shared"
REQUESTED_SIDE="right"

cd "$ROOT_DIR"

if ! command -v uv >/dev/null 2>&1; then
  echo "uv command not found. 먼저 ./scripts/bootstrap.sh 를 실행하세요."
  exit 1
fi

if [[ ! -f "$TELEOP_ENV" ]]; then
  echo "teleop 설정 파일이 없습니다: $TELEOP_ENV"
  echo "  cp config/lerobot/teleop.env.example config/lerobot/teleop.env"
  exit 1
fi

while [[ $# -gt 0 ]]; do
  case "$1" in
    --side)
      REQUESTED_SIDE="${2:-}"
      shift 2
      ;;
    *)
      echo "usage: ./scripts/lerobot/17_capture_camera_aux_pose.sh [--side <left|right>]"
      exit 2
      ;;
  esac
done

# shellcheck disable=SC1090
set -a
source "$TELEOP_ENV"
set +a
# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/lib/common_env.sh"

SELECTED_SIDE="$(normalize_side_input "$REQUESTED_SIDE")"
export_side_runtime_env "$SELECTED_SIDE"
export HF_LEROBOT_CALIBRATION="${HF_LEROBOT_CALIBRATION:-$DEFAULT_CALIBRATION_DIR}"

: "${ROBOT_PORT:?ROBOT_PORT is required}"
: "${ROBOT_ID:?ROBOT_ID is required}"

OUTPUT_PATH="$ROOT_DIR/config/lerobot/follower_${SELECTED_SIDE}_camera_aux_pose.json"

echo "[camera_aux] side=$SELECTED_SIDE follower($ROBOT_ID) @ $ROBOT_PORT"
echo "[camera_aux] 저장 파일: $OUTPUT_PATH"
echo
echo "Follower ${SELECTED_SIDE} 팔을 반대쪽 작업영역을 보는 camera_aux 자세로 맞추세요."
echo "준비되면 이어지는 프롬프트에서 ENTER 를 누르세요."

uv run python scripts/lerobot/calibration/internal/capture_rest_pose.py \
  --role follower \
  --output "$OUTPUT_PATH"
