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
source "$ROOT_DIR/scripts/lerobot/lib/common_env.sh"

export HF_LEROBOT_CALIBRATION="${HF_LEROBOT_CALIBRATION:-$DEFAULT_CALIBRATION_DIR}"
ZMQ_WAIT_TIMEOUT_S="${ZMQ_WAIT_TIMEOUT_S:-8}"
AUTO_START_ZMQ_RELAYS="${AUTO_START_ZMQ_RELAYS:-true}"
START_PREVIEW="${START_PREVIEW:-true}"
TELEOP_ENABLE_CAMERAS="${TELEOP_ENABLE_CAMERAS:-false}"
ARM_SIDE="${ARM_SIDE:-}"
TELEOP_AUTO_RELEASE_TORQUE_ON_EXIT="${TELEOP_AUTO_RELEASE_TORQUE_ON_EXIT:-false}"

SIDE_PIDS=()
RELAY_PIDS=()
PREVIEW_PIDS=()
_CLEANUP_DONE=false
_AUTO_RELEASE_DONE=false

cleanup_sides() {
  for pid in "${SIDE_PIDS[@]:-}"; do
    [[ -n "$pid" ]] && kill "$pid" 2>/dev/null || true
  done
}

auto_release_torque() {
  if [[ "$_AUTO_RELEASE_DONE" == "true" ]]; then
    return 0
  fi
  _AUTO_RELEASE_DONE=true

  if [[ "$TELEOP_AUTO_RELEASE_TORQUE_ON_EXIT" != "true" ]]; then
    return 0
  fi

  echo "[info] teleop 종료 후 토크 해제를 한 번 더 시도합니다..."
  bash "$ROOT_DIR/scripts/lerobot/90_release_all_torque.sh" || \
    echo "[warn] 자동 토크 해제에 실패했습니다. 수동으로 ./scripts/lerobot/90_release_all_torque.sh 를 실행하세요."
}

cleanup() {
  if [[ "$_CLEANUP_DONE" == "true" ]]; then
    return 0
  fi
  _CLEANUP_DONE=true

  cleanup_sides
  for pid in "${PREVIEW_PIDS[@]:-}" "${RELAY_PIDS[@]:-}"; do
    if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
      kill "$pid" 2>/dev/null || true
    fi
  done
  auto_release_torque
}
trap cleanup EXIT INT TERM

wait_for_zmq_stream() {
  local port="$1"
  local camera_name="$2"
  uv run python scripts/lerobot/diagnostics/wait_for_zmq_stream.py \
    --server-address "127.0.0.1" \
    --port "$port" \
    --camera-name "$camera_name" \
    --timeout-s "$ZMQ_WAIT_TIMEOUT_S"
}

camera_enabled() {
  local camera_key="$1"
  local all_camera_configs="$2"
  local camera_name
  camera_name="$(zmq_var "$camera_key" "CAMERA_NAME" || true)"
  [[ -n "$camera_name" ]] && [[ "$all_camera_configs" == *"camera_name: \"${camera_name}\""* ]]
}

ensure_relay_stream() {
  local camera_key="$1"
  local port camera_name relay_pid
  port="$(zmq_var "$camera_key" "PORT")"
  camera_name="$(zmq_var "$camera_key" "CAMERA_NAME")"

  if wait_for_zmq_stream "$port" "$camera_name"; then
    return 0
  fi

  if [[ "$AUTO_START_ZMQ_RELAYS" != "true" ]]; then
    return 1
  fi

  echo "[info] ${camera_key} relay를 자동 시작합니다..."
  "$ROOT_DIR/scripts/lerobot/relay/run_zmq_relay.sh" "$camera_key" &
  relay_pid=$!
  RELAY_PIDS+=("$relay_pid")

  sleep 2
  wait_for_zmq_stream "$port" "$camera_name"
  ensure_process_alive "$relay_pid" "${camera_key} relay"
}

start_preview_if_needed() {
  local camera_key="$1"
  local port camera_name preview_flag preview_pid
  port="$(zmq_var "$camera_key" "PORT")"
  camera_name="$(zmq_var "$camera_key" "CAMERA_NAME")"
  preview_flag="$(zmq_var "$camera_key" "PREVIEW" || printf '%s' "true")"

  if [[ "$START_PREVIEW" != "true" || "$preview_flag" != "true" ]]; then
    return 0
  fi

  echo "[info] ${camera_key} preview 창을 엽니다..."
  "$ROOT_DIR/scripts/lerobot/diagnostics/preview_camera.sh" "$camera_key" &
  preview_pid=$!
  PREVIEW_PIDS+=("$preview_pid")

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
if [[ "$TELEOP_ENABLE_CAMERAS" == "true" ]]; then
  for side in "${SELECTED_SIDES[@]}"; do
    side_cameras="$(side_var "$side" "ROBOT_CAMERAS" || true)"
    if [[ -z "$side_cameras" ]]; then
      side_cameras="${ROBOT_CAMERAS:-}"
    fi
    [[ -n "$side_cameras" ]] && ALL_CAMERA_CONFIGS+="$side_cameras "
  done

  if [[ "$ALL_CAMERA_CONFIGS" == *"type: zmq"* ]]; then
    echo "[info] ZMQ 카메라 스트림 준비 대기 중..."
    while IFS= read -r camera_key; do
      [[ -n "$camera_key" ]] || continue
      if camera_enabled "$camera_key" "$ALL_CAMERA_CONFIGS"; then
        ensure_relay_stream "$camera_key"
        start_preview_if_needed "$camera_key"
      fi
    done < <(zmq_camera_keys)
  fi
else
  echo "[info] 빠른 teleop 모드: 카메라를 연결하지 않습니다. 카메라 포함 확인은 15_run_teleop_with_cameras.sh 를 사용하세요."
fi

if [[ "${#SELECTED_SIDES[@]}" -gt 1 && "${DISPLAY_DATA:-false}" == "true" ]]; then
  echo "[warn] 여러 arm side를 동시에 실행할 때는 DISPLAY_DATA를 자동으로 끕니다."
  DISPLAY_DATA=false
fi

run_side() {
  local side="$1"
  local robot_type robot_port robot_id teleop_type teleop_port teleop_id robot_cameras max_relative_target

  if [[ "$HAS_SIDE_CONFIG" == "true" ]]; then
    robot_type="$(side_var "$side" "ROBOT_TYPE" || true)"
    teleop_type="$(side_var "$side" "TELEOP_TYPE" || true)"
    robot_port="$(side_var "$side" "ROBOT_PORT" || true)"
    teleop_port="$(side_var "$side" "TELEOP_PORT" || true)"
    robot_id="$(side_var "$side" "ROBOT_ID" || true)"
    teleop_id="$(side_var "$side" "TELEOP_ID" || true)"
    robot_cameras="$(side_var "$side" "ROBOT_CAMERAS" || true)"
    max_relative_target="$(side_var "$side" "MAX_RELATIVE_TARGET" || true)"

    robot_type="${robot_type:-so101_follower}"
    teleop_type="${teleop_type:-so101_leader}"
    robot_id="${robot_id:-${side}}"
    teleop_id="${teleop_id:-leader_${side}}"
    if [[ "$TELEOP_ENABLE_CAMERAS" == "true" && -z "$robot_cameras" ]]; then
      robot_cameras="${ROBOT_CAMERAS:-}"
    fi
    if [[ "$TELEOP_ENABLE_CAMERAS" != "true" ]]; then
      robot_cameras=""
    fi
    [[ -z "$max_relative_target" ]] && max_relative_target="${MAX_RELATIVE_TARGET:-}"
  else
    robot_type="${ROBOT_TYPE}"
    teleop_type="${TELEOP_TYPE}"
    robot_port="${ROBOT_PORT}"
    teleop_port="${TELEOP_PORT}"
    robot_id="${ROBOT_ID}"
    teleop_id="${TELEOP_ID}"
    if [[ "$TELEOP_ENABLE_CAMERAS" == "true" ]]; then
      robot_cameras="${ROBOT_CAMERAS:-}"
    else
      robot_cameras=""
    fi
    max_relative_target="${MAX_RELATIVE_TARGET:-}"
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
    scripts/lerobot/runtime/teleoperate_with_safety.py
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
  if [[ -n "$max_relative_target" ]]; then
    cmd+=("--robot.max_relative_target=${max_relative_target}")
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
