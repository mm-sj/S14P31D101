#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="$ROOT_DIR/config/lerobot/teleop.env"
cd "$ROOT_DIR"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "teleop 설정 파일이 없습니다: $ENV_FILE"
  echo "  cp config/lerobot/teleop.env.example config/lerobot/teleop.env"
  exit 1
fi

# shellcheck disable=SC1090
source "$ENV_FILE"
# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/common_env.sh"

REALSENSE_SERIAL="${REALSENSE_SERIAL:-248622302354}"
REALSENSE_ZMQ_PORT="${REALSENSE_ZMQ_PORT:-5555}"
REALSENSE_ZMQ_CAMERA_NAME="${REALSENSE_ZMQ_CAMERA_NAME:-front}"
SIDE_CAMERA_DEVICE="${SIDE_CAMERA_DEVICE:-/dev/video0}"
SIDE_ZMQ_PORT="${SIDE_ZMQ_PORT:-5556}"
SIDE_ZMQ_CAMERA_NAME="${SIDE_ZMQ_CAMERA_NAME:-side}"
ZMQ_WAIT_TIMEOUT_S="${ZMQ_WAIT_TIMEOUT_S:-8}"
START_PREVIEW="${START_PREVIEW:-true}"

FRONT_RELAY_PID=""
SIDE_RELAY_PID=""
FRONT_PREVIEW_PID=""
SIDE_PREVIEW_PID=""

echo "[5/5] ZMQ 스트림 상태 확인"
echo

ALL_CAMERA_CONFIGS=""
while IFS= read -r side; do
  side_cameras="$(side_var "$side" "ROBOT_CAMERAS" || true)"
  [[ -n "$side_cameras" ]] && ALL_CAMERA_CONFIGS+="$side_cameras "
done < <(arm_sides || true)
[[ -n "${ROBOT_CAMERAS:-}" ]] && ALL_CAMERA_CONFIGS+="${ROBOT_CAMERAS} "

if [[ "$START_PREVIEW" == "true" ]]; then
  echo "[mode] 미리보기 모드"
  echo "- front/side relay를 확인하고 필요하면 자동으로 시작합니다."
  echo "- 미리보기 창이 뜨면 영상이 실제로 보이는지 확인하세요."
  echo "- 두 개의 카메라 창 확인 후 ENTER 를 누르면 다음 단계로 진행합니다."
else
  echo "[mode] 자동 모드"
  echo "- 미리보기 창은 띄우지 않습니다."
  echo "- relay/stream 이 실제로 첫 프레임을 보내는지만 자동으로 판정합니다."
fi
echo

if [[ "$ALL_CAMERA_CONFIGS" != *"type: zmq"* ]]; then
  echo "ZMQ 카메라 설정이 없습니다."
  echo "- ROBOT_CAMERAS 또는 ARM_LEFT/RIGHT_ROBOT_CAMERAS 에 type: zmq 가 있어야 합니다."
  exit 0
fi

cleanup() {
  for pid_var in FRONT_PREVIEW_PID SIDE_PREVIEW_PID FRONT_RELAY_PID SIDE_RELAY_PID; do
    pid="${!pid_var:-}"
    if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
      kill "$pid" 2>/dev/null || true
    fi
  done
}
trap cleanup EXIT INT TERM

camera_enabled() {
  local camera_name="$1"
  [[ "$ALL_CAMERA_CONFIGS" == *"camera_name: \"${camera_name}\""* ]]
}

wait_for_stream() {
  local port="$1"
  local camera_name="$2"
  uv run python scripts/lerobot/wait_for_zmq_stream.py \
    --server-address 127.0.0.1 \
    --port "$port" \
    --camera-name "$camera_name" \
    --timeout-s "$ZMQ_WAIT_TIMEOUT_S"
}

ensure_relay_stream() {
  local relay_kind="$1"
  local port="$2"
  local camera_name="$3"

  if wait_for_stream "$port" "$camera_name"; then
    return 0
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
  wait_for_stream "$port" "$camera_name"
}

start_preview() {
  local preview_kind="$1"
  local port="$2"
  local camera_name="$3"

  if [[ "$START_PREVIEW" != "true" ]]; then
    return 0
  fi

  if [[ "$preview_kind" == "front" ]]; then
    "$ROOT_DIR/scripts/lerobot/preview_front.sh" "$port" "$camera_name" &
    FRONT_PREVIEW_PID=$!
  else
    "$ROOT_DIR/scripts/lerobot/preview_side.sh" "$port" "$camera_name" &
    SIDE_PREVIEW_PID=$!
  fi

  sleep 1
}

if camera_enabled "$REALSENSE_ZMQ_CAMERA_NAME"; then
  echo "[${REALSENSE_ZMQ_CAMERA_NAME}@127.0.0.1:${REALSENSE_ZMQ_PORT}]"
  ensure_relay_stream "front" "$REALSENSE_ZMQ_PORT" "$REALSENSE_ZMQ_CAMERA_NAME"
  start_preview "front" "$REALSENSE_ZMQ_PORT" "$REALSENSE_ZMQ_CAMERA_NAME"
  echo
fi

if camera_enabled "$SIDE_ZMQ_CAMERA_NAME"; then
  echo "[${SIDE_ZMQ_CAMERA_NAME}@127.0.0.1:${SIDE_ZMQ_PORT}]"
  ensure_relay_stream "side" "$SIDE_ZMQ_PORT" "$SIDE_ZMQ_CAMERA_NAME"
  start_preview "side" "$SIDE_ZMQ_PORT" "$SIDE_ZMQ_CAMERA_NAME"
  echo
fi

if [[ "$START_PREVIEW" == "true" ]]; then
  echo
  echo "[안내] 카메라 미리보기 창이 떠야 합니다. 영상이 실제로 보이는지 확인하세요."
  read -r -p "front/side 미리보기 창이 모두 잘 보이면 ENTER 를 누르세요 (취소: Ctrl+C): "
else
  echo "[판정]"
  echo "OK: front/side ZMQ 스트림에서 첫 프레임 수신이 확인되었습니다."
fi
