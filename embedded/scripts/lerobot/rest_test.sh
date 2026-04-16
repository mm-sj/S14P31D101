#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TELEOP_ENV="$ROOT_DIR/config/lerobot/teleop.env"
LEADER_REST_POSE="$ROOT_DIR/config/lerobot/leader_rest_pose.json"
FOLLOWER_REST_POSE="$ROOT_DIR/config/lerobot/follower_rest_pose.json"
DEFAULT_CALIBRATION_DIR="$ROOT_DIR/calibration/lerobot/shared"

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

if [[ ! -f "$LEADER_REST_POSE" ]]; then
  echo "leader_rest_pose.json 이 없습니다: $LEADER_REST_POSE"
  echo "먼저 ./scripts/lerobot/capture_rest_pose.sh leader 로 rest 자세를 캡처하세요."
  exit 1
fi

if [[ ! -f "$FOLLOWER_REST_POSE" ]]; then
  echo "follower_rest_pose.json 이 없습니다: $FOLLOWER_REST_POSE"
  echo "먼저 ./scripts/lerobot/capture_rest_pose.sh follower 로 rest 자세를 캡처하세요."
  exit 1
fi

MODE="${1:-prep}"
if [[ "$MODE" != "prep" && "$MODE" != "park" ]]; then
  echo "usage: ./scripts/lerobot/rest_test.sh [prep|park]"
  exit 2
fi

set -a
# shellcheck disable=SC1090
source "$TELEOP_ENV"
set +a

export HF_LEROBOT_CALIBRATION="${HF_LEROBOT_CALIBRATION:-$DEFAULT_CALIBRATION_DIR}"

exec uv run python scripts/lerobot/goto_rest.py \
  --mode="$MODE" \
  --leader-rest-pose "$LEADER_REST_POSE" \
  --follower-rest-pose "$FOLLOWER_REST_POSE"
