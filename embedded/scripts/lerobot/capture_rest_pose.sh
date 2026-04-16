#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TELEOP_ENV="$ROOT_DIR/config/lerobot/teleop.env"
DEFAULT_CALIBRATION_DIR="$ROOT_DIR/calibration/lerobot/shared"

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

export HF_LEROBOT_CALIBRATION="${HF_LEROBOT_CALIBRATION:-$DEFAULT_CALIBRATION_DIR}"

: "${TELEOP_PORT:?TELEOP_PORT is required}"
: "${TELEOP_ID:?TELEOP_ID is required}"

ROLE="${1:-leader}"
case "$ROLE" in
  leader)
    OUTPUT_PATH="$ROOT_DIR/config/lerobot/leader_rest_pose.json"
    ;;
  follower)
    : "${ROBOT_PORT:?ROBOT_PORT is required}"
    : "${ROBOT_ID:?ROBOT_ID is required}"
    OUTPUT_PATH="$ROOT_DIR/config/lerobot/follower_rest_pose.json"
    ;;
  *)
    echo "usage: ./scripts/lerobot/capture_rest_pose.sh [leader|follower]"
    exit 2
    ;;
esac

uv run python scripts/lerobot/capture_rest_pose.py \
  --role "$ROLE" \
  --output "$OUTPUT_PATH"
