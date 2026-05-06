#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TELEOP_ENV="$ROOT_DIR/config/lerobot/teleop.env"
cd "$ROOT_DIR"

cat <<'EOF'
[legacy] 21_record_with_preview.sh는 ZMQ relay preview용 legacy wrapper입니다.
[legacy] direct/raw record 표준 workflow에서는 사용하지 않습니다.
[legacy] 기본 record는 DISPLAY_DATA=true 상태로 ./scripts/lerobot/20_record_pen.sh를 실행하세요.
EOF

if [[ ! -f "$TELEOP_ENV" ]]; then
  echo "teleop 설정 파일이 없습니다: $TELEOP_ENV"
  echo "  cp config/lerobot/teleop.env.example config/lerobot/teleop.env"
  exit 1
fi

# shellcheck disable=SC1090
set -a
source "$TELEOP_ENV"
set +a
# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/lib/common_env.sh"

START_PREVIEW="${START_PREVIEW:-true}"
SELECTED_SIDE="$(resolve_selected_side "${ARM_SIDE:-}" || true)"

if [[ -n "${ARM_SIDES:-}" && -z "$SELECTED_SIDE" ]]; then
  echo "record_with_preview는 한 번에 한 side만 실행합니다. ARM_SIDE=left 또는 ARM_SIDE=right 로 지정하세요."
  exit 2
fi
if [[ -n "$SELECTED_SIDE" ]]; then
  export_side_runtime_env "$SELECTED_SIDE"
fi

RELAY_PIDS=()
PREVIEW_PIDS=()

ACTIVE_CAMERA_CONFIGS="${ROBOT_CAMERAS:-}"

cleanup() {
  for pid in "${PREVIEW_PIDS[@]:-}" "${RELAY_PIDS[@]:-}"; do
    if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
      kill "$pid" 2>/dev/null || true
    fi
  done
}
trap cleanup EXIT INT TERM

camera_enabled() {
  local camera_key="$1"
  local camera_name
  camera_name="$(zmq_var "$camera_key" "CAMERA_NAME" || true)"
  [[ -n "$camera_name" ]] && [[ "$ACTIVE_CAMERA_CONFIGS" == *"camera_name: \"${camera_name}\""* ]]
}

while IFS= read -r camera_key; do
  [[ -n "$camera_key" ]] || continue
  if camera_enabled "$camera_key"; then
    echo "=== Starting ${camera_key} relay ==="
    "$ROOT_DIR/scripts/lerobot/relay/run_zmq_relay.sh" "$camera_key" &
    relay_pid=$!
    RELAY_PIDS+=("$relay_pid")
    sleep 2
    if ! kill -0 "$relay_pid" 2>/dev/null; then
      echo "[error] ${camera_key} relay가 바로 종료되었습니다."
      exit 1
    fi
  fi
done < <(zmq_camera_keys)

if [[ "$START_PREVIEW" == "true" ]]; then
  while IFS= read -r camera_key; do
    [[ -n "$camera_key" ]] || continue
    if camera_enabled "$camera_key"; then
      echo "=== Starting ${camera_key} preview window ==="
      "$ROOT_DIR/scripts/lerobot/diagnostics/preview_camera.sh" "$camera_key" &
      preview_pid=$!
      PREVIEW_PIDS+=("$preview_pid")
      sleep 1
    fi
  done < <(zmq_camera_keys)
fi

echo "=== Starting record ==="
"$ROOT_DIR/scripts/lerobot/20_record_pen.sh"
