#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TELEOP_ENV="$ROOT_DIR/config/lerobot/teleop.env"
DEFAULT_CALIBRATION_DIR="$ROOT_DIR/calibration/lerobot/shared"
REQUESTED_SIDE=""

cd "$ROOT_DIR"

if ! command -v uv >/dev/null 2>&1; then
  echo "uv command not found."
  echo "먼저 ./scripts/bootstrap.sh 를 실행하세요."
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
      break
      ;;
  esac
done

MODE="${1:-prep}"
if [[ "$MODE" != "prep" && "$MODE" != "park" ]]; then
  echo "usage: ./scripts/lerobot/14_rest_test.sh [--side <left|right>] [prep|park]"
  exit 2
fi

set -a
# shellcheck disable=SC1090
source "$TELEOP_ENV"
set +a
# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/lib/common_env.sh"

SELECTED_SIDE="$(resolve_selected_side "$REQUESTED_SIDE" || true)"
if [[ -n "${ARM_SIDES:-}" && -z "$SELECTED_SIDE" ]]; then
  echo "여러 side 가 설정되어 있습니다. --side <left|right> 를 지정하세요."
  exit 2
fi
if [[ -n "$SELECTED_SIDE" ]]; then
  export_side_runtime_env "$SELECTED_SIDE"
  LEADER_REST_POSE="$ROOT_DIR/config/lerobot/leader_${SELECTED_SIDE}_rest_pose.json"
  FOLLOWER_REST_POSE="$ROOT_DIR/config/lerobot/follower_${SELECTED_SIDE}_rest_pose.json"
else
  LEADER_REST_POSE="$ROOT_DIR/config/lerobot/leader_rest_pose.json"
  FOLLOWER_REST_POSE="$ROOT_DIR/config/lerobot/follower_rest_pose.json"
fi

if [[ ! -f "$LEADER_REST_POSE" ]]; then
  echo "leader rest pose json 이 없습니다: $LEADER_REST_POSE"
  echo "먼저 ./scripts/lerobot/13_capture_rest_pose.sh ${SELECTED_SIDE:+--side $SELECTED_SIDE }leader 로 rest 자세를 캡처하세요."
  exit 1
fi

if [[ ! -f "$FOLLOWER_REST_POSE" ]]; then
  echo "follower rest pose json 이 없습니다: $FOLLOWER_REST_POSE"
  echo "먼저 ./scripts/lerobot/13_capture_rest_pose.sh ${SELECTED_SIDE:+--side $SELECTED_SIDE }follower 로 rest 자세를 캡처하세요."
  exit 1
fi

export HF_LEROBOT_CALIBRATION="${HF_LEROBOT_CALIBRATION:-$DEFAULT_CALIBRATION_DIR}"

exec uv run python scripts/lerobot/calibration/internal/goto_rest.py \
  --mode="$MODE" \
  --leader-rest-pose "$LEADER_REST_POSE" \
  --follower-rest-pose "$FOLLOWER_REST_POSE"
