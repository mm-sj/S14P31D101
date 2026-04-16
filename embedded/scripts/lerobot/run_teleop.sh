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
REALSENSE_SERIAL="${REALSENSE_SERIAL:-248622302354}"
REALSENSE_ZMQ_PORT="${REALSENSE_ZMQ_PORT:-5555}"
REALSENSE_ZMQ_CAMERA_NAME="${REALSENSE_ZMQ_CAMERA_NAME:-front}"
SIDE_CAMERA_DEVICE="${SIDE_CAMERA_DEVICE:-/dev/video0}"
SIDE_ZMQ_PORT="${SIDE_ZMQ_PORT:-5556}"
SIDE_ZMQ_CAMERA_NAME="${SIDE_ZMQ_CAMERA_NAME:-side}"
ZMQ_WAIT_TIMEOUT_S="${ZMQ_WAIT_TIMEOUT_S:-8}"
AUTO_START_ZMQ_RELAYS="${AUTO_START_ZMQ_RELAYS:-true}"
START_PREVIEW="${START_PREVIEW:-true}"

FRONT_RELAY_PID=""
SIDE_RELAY_PID=""
FRONT_PREVIEW_PID=""
SIDE_PREVIEW_PID=""

: "${ROBOT_TYPE:?ROBOT_TYPE is required}"
: "${ROBOT_PORT:?ROBOT_PORT is required}"
: "${ROBOT_ID:?ROBOT_ID is required}"
: "${TELEOP_TYPE:?TELEOP_TYPE is required}"
: "${TELEOP_PORT:?TELEOP_PORT is required}"
: "${TELEOP_ID:?TELEOP_ID is required}"

cleanup() {
  for pid_var in FRONT_PREVIEW_PID SIDE_PREVIEW_PID FRONT_RELAY_PID SIDE_RELAY_PID; do
    pid="${!pid_var:-}"
    if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
      kill "$pid" 2>/dev/null || true
    fi
  done
}
trap cleanup EXIT INT TERM

wait_for_zmq_stream() {
  local port="$1"
  local camera_name="$2"
  uv run python scripts/lerobot/wait_for_zmq_stream.py \
    --server-address "127.0.0.1" \
    --port "$port" \
    --camera-name "$camera_name" \
    --timeout-s "$ZMQ_WAIT_TIMEOUT_S"
}

camera_enabled() {
  local camera_name="$1"
  [[ "${ROBOT_CAMERAS:-}" == *"camera_name: \"${camera_name}\""* ]]
}

ensure_relay_stream() {
  local relay_kind="$1"
  local port="$2"
  local camera_name="$3"

  if wait_for_zmq_stream "$port" "$camera_name"; then
    return 0
  fi

  if [[ "$AUTO_START_ZMQ_RELAYS" != "true" ]]; then
    return 1
  fi

  if [[ "$relay_kind" == "front" ]]; then
    echo "[info] front relay를 자동 시작합니다..."
    "$ROOT_DIR/scripts/lerobot/run_realsense_relay.sh" \
      "$REALSENSE_SERIAL" \
      "$REALSENSE_ZMQ_PORT" \
      "$REALSENSE_ZMQ_CAMERA_NAME" &
    FRONT_RELAY_PID=$!
  else
    echo "[info] side relay를 자동 시작합니다..."
    "$ROOT_DIR/scripts/lerobot/run_side_relay.sh" \
      "$SIDE_CAMERA_DEVICE" \
      "$SIDE_ZMQ_PORT" \
      "$SIDE_ZMQ_CAMERA_NAME" &
    SIDE_RELAY_PID=$!
  fi

  sleep 2
  wait_for_zmq_stream "$port" "$camera_name"
}

start_preview_if_needed() {
  local preview_kind="$1"
  local port="$2"
  local camera_name="$3"

  if [[ "$START_PREVIEW" != "true" ]]; then
    return 0
  fi

  if [[ "$preview_kind" == "front" ]]; then
    echo "[info] front preview 창을 엽니다..."
    "$ROOT_DIR/scripts/lerobot/preview_front.sh" "$port" "$camera_name" &
    FRONT_PREVIEW_PID=$!
  else
    echo "[info] side preview 창을 엽니다..."
    "$ROOT_DIR/scripts/lerobot/preview_side.sh" "$port" "$camera_name" &
    SIDE_PREVIEW_PID=$!
  fi

  sleep 1
}

ensure_process_alive() {
  local pid="$1"
  local name="$2"
  if ! kill -0 "$pid" 2>/dev/null; then
    echo "[error] ${name}가 바로 종료되었습니다. 위 로그를 확인하세요."
    return 1
  fi
}

if [[ "${ROBOT_CAMERAS:-}" == *"type: zmq"* ]]; then
  echo "[info] ZMQ 카메라 스트림 준비 대기 중..."
  if camera_enabled "$REALSENSE_ZMQ_CAMERA_NAME"; then
    ensure_relay_stream "front" "$REALSENSE_ZMQ_PORT" "$REALSENSE_ZMQ_CAMERA_NAME"
    if [[ -n "$FRONT_RELAY_PID" ]]; then
      ensure_process_alive "$FRONT_RELAY_PID" "front relay"
    fi
    start_preview_if_needed "front" "$REALSENSE_ZMQ_PORT" "$REALSENSE_ZMQ_CAMERA_NAME"
  fi
  if camera_enabled "$SIDE_ZMQ_CAMERA_NAME"; then
    ensure_relay_stream "side" "$SIDE_ZMQ_PORT" "$SIDE_ZMQ_CAMERA_NAME"
    if [[ -n "$SIDE_RELAY_PID" ]]; then
      ensure_process_alive "$SIDE_RELAY_PID" "side relay"
    fi
    start_preview_if_needed "side" "$SIDE_ZMQ_PORT" "$SIDE_ZMQ_CAMERA_NAME"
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
