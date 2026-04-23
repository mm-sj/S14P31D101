#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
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
source "$ROOT_DIR/scripts/lerobot/lib/common_env.sh"

ZMQ_WAIT_TIMEOUT_S="${ZMQ_WAIT_TIMEOUT_S:-8}"
START_PREVIEW="${START_PREVIEW:-true}"

RELAY_PIDS=()
PREVIEW_PIDS=()
LOG_DIR="$(mktemp -d)"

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
  echo "- 사용 중인 ZMQ camera relay를 확인하고 필요하면 자동으로 시작합니다."
  echo "- 미리보기 창이 뜨면 영상이 실제로 보이는지 확인하세요."
  echo "- 필요한 카메라 창이 모두 뜨면 ENTER 를 누르면 다음 단계로 진행합니다."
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
  for pid in "${PREVIEW_PIDS[@]:-}" "${RELAY_PIDS[@]:-}"; do
    if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
      kill "$pid" 2>/dev/null || true
    fi
  done
  rm -rf "$LOG_DIR"
}
trap cleanup EXIT INT TERM

camera_enabled() {
  local camera_key="$1"
  local camera_name
  camera_name="$(zmq_var "$camera_key" "CAMERA_NAME" || true)"
  [[ -n "$camera_name" ]] && [[ "$ALL_CAMERA_CONFIGS" == *"camera_name: \"${camera_name}\""* ]]
}

wait_for_stream() {
  local port="$1"
  local camera_name="$2"
  uv run python scripts/lerobot/diagnostics/wait_for_zmq_stream.py \
    --server-address 127.0.0.1 \
    --port "$port" \
    --camera-name "$camera_name" \
    --timeout-s "$ZMQ_WAIT_TIMEOUT_S"
}

ensure_relay_stream() {
  local camera_key="$1"
  local port camera_name relay_pid relay_log
  port="$(zmq_var "$camera_key" "PORT")"
  camera_name="$(zmq_var "$camera_key" "CAMERA_NAME")"

  if wait_for_stream "$port" "$camera_name"; then
    return 0
  fi

  echo "[info] ${camera_key} relay를 자동 시작합니다..."
  relay_log="$LOG_DIR/${camera_key}.relay.log"
  "$ROOT_DIR/scripts/lerobot/relay/run_zmq_relay.sh" "$camera_key" >"$relay_log" 2>&1 &
  relay_pid=$!
  RELAY_PIDS+=("$relay_pid")

  sleep 2
  if ! kill -0 "$relay_pid" 2>/dev/null; then
    echo "[error] ${camera_key} relay가 바로 종료되었습니다."
    echo "[relay log: ${camera_key}]"
    sed -n '1,120p' "$relay_log" || true
    return 1
  fi

  if wait_for_stream "$port" "$camera_name"; then
    return 0
  fi

  echo "[error] ${camera_key} relay는 실행 중이지만 첫 프레임을 보내지 못했습니다."
  echo "[relay log: ${camera_key}]"
  sed -n '1,120p' "$relay_log" || true
  return 1
}

start_preview() {
  local camera_key="$1"
  local preview_flag preview_pid
  preview_flag="$(zmq_var "$camera_key" "PREVIEW" || printf '%s' "true")"

  if [[ "$START_PREVIEW" != "true" || "$preview_flag" != "true" ]]; then
    return 0
  fi

  "$ROOT_DIR/scripts/lerobot/diagnostics/preview_camera.sh" "$camera_key" &
  preview_pid=$!
  PREVIEW_PIDS+=("$preview_pid")

  sleep 1
}

while IFS= read -r camera_key; do
  [[ -n "$camera_key" ]] || continue
  if camera_enabled "$camera_key"; then
    echo "[$(zmq_var "$camera_key" "CAMERA_NAME")@127.0.0.1:$(zmq_var "$camera_key" "PORT")]"
    ensure_relay_stream "$camera_key"
    start_preview "$camera_key"
    echo
  fi
done < <(zmq_camera_keys)

if [[ "$START_PREVIEW" == "true" ]]; then
  echo
  echo "[안내] 카메라 미리보기 창이 떠야 합니다. 영상이 실제로 보이는지 확인하세요."
  read -r -p "필요한 미리보기 창이 모두 잘 보이면 ENTER 를 누르세요 (취소: Ctrl+C): "
else
  echo "[판정]"
  echo "OK: 사용 중인 ZMQ 스트림에서 첫 프레임 수신이 확인되었습니다."
fi
