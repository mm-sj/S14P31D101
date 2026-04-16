#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="$ROOT_DIR/config/lerobot/teleop.env"
DEFAULT_CALIBRATION_DIR="$ROOT_DIR/calibration/lerobot/shared"

cd "$ROOT_DIR"

if ! command -v uv >/dev/null 2>&1; then
  echo "uv command not found."
  echo "먼저 uv를 설치한 뒤 ./scripts/bootstrap.sh 를 실행하세요."
  exit 1
fi

if [[ ! -f "$ENV_FILE" ]]; then
  echo "teleop 설정 파일이 없습니다: $ENV_FILE"
  echo "예시 파일을 복사해서 채우세요:"
  echo "  cp config/lerobot/teleop.env.example config/lerobot/teleop.env"
  exit 1
fi

# shellcheck disable=SC1090
source "$ENV_FILE"

export HF_LEROBOT_CALIBRATION="${HF_LEROBOT_CALIBRATION:-$DEFAULT_CALIBRATION_DIR}"
REALSENSE_ZMQ_PORT="${REALSENSE_ZMQ_PORT:-5555}"
REALSENSE_ZMQ_CAMERA_NAME="${REALSENSE_ZMQ_CAMERA_NAME:-front}"
SIDE_ZMQ_PORT="${SIDE_ZMQ_PORT:-5556}"
SIDE_ZMQ_CAMERA_NAME="${SIDE_ZMQ_CAMERA_NAME:-side}"
ZMQ_WAIT_TIMEOUT_S="${ZMQ_WAIT_TIMEOUT_S:-8}"

: "${ROBOT_TYPE:?ROBOT_TYPE is required}"
: "${ROBOT_PORT:?ROBOT_PORT is required}"
: "${ROBOT_ID:?ROBOT_ID is required}"
: "${TELEOP_TYPE:?TELEOP_TYPE is required}"
: "${TELEOP_PORT:?TELEOP_PORT is required}"
: "${TELEOP_ID:?TELEOP_ID is required}"

wait_for_zmq_stream() {
  local port="$1"
  local camera_name="$2"
  uv run python scripts/lerobot/wait_for_zmq_stream.py \
    --server-address "127.0.0.1" \
    --port "$port" \
    --camera-name "$camera_name" \
    --timeout-s "$ZMQ_WAIT_TIMEOUT_S"
}

if [[ "${ROBOT_CAMERAS:-}" == *"type: zmq"* ]]; then
  echo "[info] ZMQ 카메라 스트림 준비 대기 중..."
  if [[ "${ROBOT_CAMERAS:-}" == *"camera_name: \"${REALSENSE_ZMQ_CAMERA_NAME}\""* ]]; then
    wait_for_zmq_stream "$REALSENSE_ZMQ_PORT" "$REALSENSE_ZMQ_CAMERA_NAME"
  fi
  if [[ "${ROBOT_CAMERAS:-}" == *"camera_name: \"${SIDE_ZMQ_CAMERA_NAME}\""* ]]; then
    wait_for_zmq_stream "$SIDE_ZMQ_PORT" "$SIDE_ZMQ_CAMERA_NAME"
  fi
fi

CMD=(
  uv
  run
  python
  scripts/lerobot/teleoperate_with_zmq.py
  "--robot.type=${ROBOT_TYPE}"
  "--robot.port=${ROBOT_PORT}"
  "--robot.id=${ROBOT_ID}"
  "--teleop.type=${TELEOP_TYPE}"
  "--teleop.port=${TELEOP_PORT}"
  "--teleop.id=${TELEOP_ID}"
)

if [[ -n "${ROBOT_CAMERAS:-}" ]]; then
  CMD+=("--robot.cameras=${ROBOT_CAMERAS}")
fi

if [[ -n "${DISPLAY_DATA:-}" ]]; then
  CMD+=("--display_data=${DISPLAY_DATA}")
fi

printf 'Running:'
printf ' %q' "${CMD[@]}"
printf '\n'

"${CMD[@]}"
