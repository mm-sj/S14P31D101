#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TELEOP_ENV="$ROOT_DIR/config/lerobot/teleop.env"
cd "$ROOT_DIR"

if [[ ! -f "$TELEOP_ENV" ]]; then
  echo "teleop 설정 파일이 없습니다: $TELEOP_ENV"
  echo "  cp config/lerobot/teleop.env.example config/lerobot/teleop.env"
  exit 1
fi

# shellcheck disable=SC1090
set -a
source "$TELEOP_ENV"
set +a

REALSENSE_SERIAL="${REALSENSE_SERIAL:-248622302354}"
REALSENSE_ZMQ_PORT="${REALSENSE_ZMQ_PORT:-5555}"
REALSENSE_ZMQ_CAMERA_NAME="${REALSENSE_ZMQ_CAMERA_NAME:-front}"
SIDE_CAMERA_DEVICE="${SIDE_CAMERA_DEVICE:-/dev/video0}"
SIDE_ZMQ_PORT="${SIDE_ZMQ_PORT:-5556}"
SIDE_ZMQ_CAMERA_NAME="${SIDE_ZMQ_CAMERA_NAME:-side}"
START_PREVIEW="${START_PREVIEW:-true}"

FRONT_RELAY_PID=""
SIDE_RELAY_PID=""
FRONT_PREVIEW_PID=""
SIDE_PREVIEW_PID=""

cleanup() {
  for pid_var in FRONT_PREVIEW_PID SIDE_PREVIEW_PID FRONT_RELAY_PID SIDE_RELAY_PID; do
    pid="${!pid_var:-}"
    if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
      kill "$pid" 2>/dev/null || true
    fi
  done
}
trap cleanup EXIT INT TERM

echo "=== Starting RealSense relay ==="
"$ROOT_DIR/scripts/lerobot/run_realsense_relay.sh" \
  "$REALSENSE_SERIAL" \
  "$REALSENSE_ZMQ_PORT" \
  "$REALSENSE_ZMQ_CAMERA_NAME" &
FRONT_RELAY_PID=$!

sleep 2
if ! kill -0 "$FRONT_RELAY_PID" 2>/dev/null; then
  echo "[error] RealSense relay가 바로 종료되었습니다."
  exit 1
fi

echo "=== Starting side camera relay ==="
"$ROOT_DIR/scripts/lerobot/run_side_relay.sh" \
  "$SIDE_CAMERA_DEVICE" \
  "$SIDE_ZMQ_PORT" \
  "$SIDE_ZMQ_CAMERA_NAME" &
SIDE_RELAY_PID=$!

sleep 2
if ! kill -0 "$SIDE_RELAY_PID" 2>/dev/null; then
  echo "[error] side camera relay가 바로 종료되었습니다."
  exit 1
fi

if [[ "$START_PREVIEW" == "true" ]]; then
  echo "=== Starting front preview window ==="
  "$ROOT_DIR/scripts/lerobot/preview_front.sh" \
    "$REALSENSE_ZMQ_PORT" \
    "$REALSENSE_ZMQ_CAMERA_NAME" &
  FRONT_PREVIEW_PID=$!
  sleep 1

  echo "=== Starting side preview window ==="
  "$ROOT_DIR/scripts/lerobot/preview_side.sh" \
    "$SIDE_ZMQ_PORT" \
    "$SIDE_ZMQ_CAMERA_NAME" &
  SIDE_PREVIEW_PID=$!
  sleep 1
fi

echo "=== Starting record ==="
"$ROOT_DIR/scripts/lerobot/record_pen.sh"
