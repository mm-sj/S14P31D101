#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TELEOP_ENV="$ROOT_DIR/config/lerobot/teleop.env"
DEFAULT_CALIBRATION_DIR="$ROOT_DIR/calibration/lerobot/shared"
REQUESTED_SIDE="right"
MODE="move"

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
    move|hold)
      MODE="$1"
      shift
      ;;
    *)
      echo "usage: ./scripts/lerobot/18_camera_aux_test.sh [--side <left|right>] [move|hold]"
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

POSE_PATH="$ROOT_DIR/config/lerobot/follower_${SELECTED_SIDE}_camera_aux_pose.json"
if [[ ! -f "$POSE_PATH" ]]; then
  echo "camera_aux pose json 이 없습니다: $POSE_PATH"
  echo "먼저 ./scripts/lerobot/17_capture_camera_aux_pose.sh --side $SELECTED_SIDE 를 실행하세요."
  exit 1
fi

CMD=(
  uv run python scripts/lerobot/calibration/internal/goto_follower_pose.py
  --pose "$POSE_PATH"
)
if [[ "$MODE" == "hold" ]]; then
  CMD+=(--hold)
fi

echo "[camera_aux] side=$SELECTED_SIDE mode=$MODE pose=$POSE_PATH"
exec "${CMD[@]}"
