#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TELEOP_ENV="$ROOT_DIR/config/lerobot/teleop.env"
DEFAULT_CALIBRATION_DIR="$ROOT_DIR/calibration/lerobot/shared"
REQUESTED_SIDE=""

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

# shellcheck disable=SC1090
set -a
source "$TELEOP_ENV"
set +a
# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/lib/common_env.sh"

export HF_LEROBOT_CALIBRATION="${HF_LEROBOT_CALIBRATION:-$DEFAULT_CALIBRATION_DIR}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --side)
      REQUESTED_SIDE="${2:-}"
      shift 2
      ;;
    *)
      break
      ;;
  esac
done

SELECTED_SIDE="$(resolve_selected_side "$REQUESTED_SIDE" || true)"
if [[ -n "${ARM_SIDES:-}" && -z "$SELECTED_SIDE" ]]; then
  echo "여러 side 가 설정되어 있습니다. --side <left|right> 를 지정하세요."
  exit 2
fi
if [[ -n "$SELECTED_SIDE" ]]; then
  export_side_runtime_env "$SELECTED_SIDE"
fi

ROLE="${1:-leader}"
case "$ROLE" in
  leader)
    : "${TELEOP_PORT:?TELEOP_PORT is required}"
    : "${TELEOP_ID:?TELEOP_ID is required}"
    if [[ -n "$SELECTED_SIDE" ]]; then
      OUTPUT_PATH="$ROOT_DIR/config/lerobot/leader_${SELECTED_SIDE}_rest_pose.json"
    else
      OUTPUT_PATH="$ROOT_DIR/config/lerobot/leader_rest_pose.json"
    fi
    ;;
  follower)
    : "${ROBOT_PORT:?ROBOT_PORT is required}"
    : "${ROBOT_ID:?ROBOT_ID is required}"
    if [[ -n "$SELECTED_SIDE" ]]; then
      OUTPUT_PATH="$ROOT_DIR/config/lerobot/follower_${SELECTED_SIDE}_rest_pose.json"
    else
      OUTPUT_PATH="$ROOT_DIR/config/lerobot/follower_rest_pose.json"
    fi
    ;;
  *)
    echo "usage: ./scripts/lerobot/13_capture_rest_pose.sh [--side <left|right>] [leader|follower]"
    exit 2
    ;;
esac

uv run python scripts/lerobot/calibration/internal/capture_rest_pose.py \
  --role "$ROLE" \
  --output "$OUTPUT_PATH"
