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
# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/common_env.sh"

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
ARM_SIDE="${ARM_SIDE:-}"

FRONT_RELAY_PID=""
SIDE_RELAY_PID=""
FRONT_PREVIEW_PID=""
SIDE_PREVIEW_PID=""
SIDE_PIDS=()

cleanup_sides() {
  for pid in "${SIDE_PIDS[@]:-}"; do
    [[ -n "$pid" ]] && kill "$pid" 2>/dev/null || true
  done
}

cleanup() {
  cleanup_sides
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
  local all_camera_configs="$2"
  [[ "$all_camera_configs" == *"camera_name: \"${camera_name}\""* ]]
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

SELECTED_SIDES=()
HAS_SIDE_CONFIG=false
mapfile -t CONFIGURED_SIDES < <(arm_sides || true)
if [[ "${#CONFIGURED_SIDES[@]}" -gt 0 ]]; then
  HAS_SIDE_CONFIG=true
  if [[ -n "$ARM_SIDE" ]]; then
    SELECTED_SIDES+=("$(normalize_side_strict "$ARM_SIDE")")
  else
    SELECTED_SIDES=("${CONFIGURED_SIDES[@]}")
  fi
else
  : "${ROBOT_TYPE:?ROBOT_TYPE is required}"
  : "${ROBOT_PORT:?ROBOT_PORT is required}"
  : "${ROBOT_ID:?ROBOT_ID is required}"
  : "${TELEOP_TYPE:?TELEOP_TYPE is required}"
  : "${TELEOP_PORT:?TELEOP_PORT is required}"
  : "${TELEOP_ID:?TELEOP_ID is required}"
  SELECTED_SIDES+=("left")
fi

ALL_CAMERA_CONFIGS=""
for side in "${SELECTED_SIDES[@]}"; do
  side_cameras="$(side_var "$side" "ROBOT_CAMERAS" || true)"
  if [[ -z "$side_cameras" && "$side" == "left" ]]; then
    side_cameras="${ROBOT_CAMERAS:-}"
  fi
  [[ -n "$side_cameras" ]] && ALL_CAMERA_CONFIGS+="$side_cameras "
done

if [[ "$ALL_CAMERA_CONFIGS" == *"type: zmq"* ]]; then
  echo "[info] ZMQ 카메라 스트림 준비 대기 중..."
  if camera_enabled "$REALSENSE_ZMQ_CAMERA_NAME" "$ALL_CAMERA_CONFIGS"; then
    ensure_relay_stream "front" "$REALSENSE_ZMQ_PORT" "$REALSENSE_ZMQ_CAMERA_NAME"
    if [[ -n "$FRONT_RELAY_PID" ]]; then
      ensure_process_alive "$FRONT_RELAY_PID" "front relay"
    fi
    start_preview_if_needed "front" "$REALSENSE_ZMQ_PORT" "$REALSENSE_ZMQ_CAMERA_NAME"
  fi
  if camera_enabled "$SIDE_ZMQ_CAMERA_NAME" "$ALL_CAMERA_CONFIGS"; then
    ensure_relay_stream "side" "$SIDE_ZMQ_PORT" "$SIDE_ZMQ_CAMERA_NAME"
    if [[ -n "$SIDE_RELAY_PID" ]]; then
      ensure_process_alive "$SIDE_RELAY_PID" "side relay"
    fi
    start_preview_if_needed "side" "$SIDE_ZMQ_PORT" "$SIDE_ZMQ_CAMERA_NAME"
  fi
fi

if [[ "${#SELECTED_SIDES[@]}" -gt 1 && "${DISPLAY_DATA:-false}" == "true" ]]; then
  echo "[warn] 여러 arm side를 동시에 실행할 때는 DISPLAY_DATA를 자동으로 끕니다."
  DISPLAY_DATA=false
fi

run_side() {
  local side="$1"
  local robot_type robot_port robot_id teleop_type teleop_port teleop_id robot_cameras

  if [[ "$HAS_SIDE_CONFIG" == "true" ]]; then
    robot_type="$(side_var "$side" "ROBOT_TYPE" || true)"
    teleop_type="$(side_var "$side" "TELEOP_TYPE" || true)"
    robot_port="$(side_var "$side" "ROBOT_PORT" || true)"
    teleop_port="$(side_var "$side" "TELEOP_PORT" || true)"
    robot_id="$(side_var "$side" "ROBOT_ID" || true)"
    teleop_id="$(side_var "$side" "TELEOP_ID" || true)"
    robot_cameras="$(side_var "$side" "ROBOT_CAMERAS" || true)"

    robot_type="${robot_type:-so101_follower}"
    teleop_type="${teleop_type:-so101_leader}"
    robot_id="${robot_id:-follower_${side}}"
    teleop_id="${teleop_id:-leader_${side}}"
    [[ -z "$robot_cameras" && "$side" == "left" ]] && robot_cameras="${ROBOT_CAMERAS:-}"
  else
    robot_type="${ROBOT_TYPE}"
    teleop_type="${TELEOP_TYPE}"
    robot_port="${ROBOT_PORT}"
    teleop_port="${TELEOP_PORT}"
    robot_id="${ROBOT_ID}"
    teleop_id="${TELEOP_ID}"
    robot_cameras="${ROBOT_CAMERAS:-}"
  fi

  : "${robot_type:?robot_type is required}"
  : "${robot_port:?robot_port is required}"
  : "${robot_id:?robot_id is required}"
  : "${teleop_type:?teleop_type is required}"
  : "${teleop_port:?teleop_port is required}"
  : "${teleop_id:?teleop_id is required}"

  local -a cmd=(
    uv
    run
    python
    scripts/lerobot/teleoperate_with_zmq.py
    "--robot.type=${robot_type}"
    "--robot.port=${robot_port}"
    "--robot.id=${robot_id}"
    "--teleop.type=${teleop_type}"
    "--teleop.port=${teleop_port}"
    "--teleop.id=${teleop_id}"
  )

  if [[ -n "$robot_cameras" ]]; then
    cmd+=("--robot.cameras=${robot_cameras}")
  fi
  if [[ -n "${DISPLAY_DATA:-}" ]]; then
    cmd+=("--display_data=${DISPLAY_DATA}")
  fi

  printf '[%s] Running:' "$side"
  printf ' %q' "${cmd[@]}"
  printf '\n'

  "${cmd[@]}" &
  SIDE_PIDS+=("$!")
}

for side in "${SELECTED_SIDES[@]}"; do
  run_side "$side"
done

status=0
for pid in "${SIDE_PIDS[@]}"; do
  if ! wait "$pid"; then
    status=1
  fi
done

exit "$status"
