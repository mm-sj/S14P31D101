#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
ENV_FILE="$ROOT_DIR/config/lerobot/teleop.env"
CAMERA_KEY="${1:-front}"

cd "$ROOT_DIR"

if [[ -f "$ENV_FILE" ]]; then
  # shellcheck disable=SC1090
  source "$ENV_FILE"
fi
# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/lib/common_env.sh"

CAMERA_KEY="$(normalize_camera_key "$CAMERA_KEY")"
PORT="$(zmq_var "$CAMERA_KEY" "PORT")"
CAMERA_NAME="$(zmq_var "$CAMERA_KEY" "CAMERA_NAME")"
WIDTH="$(zmq_var "$CAMERA_KEY" "WIDTH")"
HEIGHT="$(zmq_var "$CAMERA_KEY" "HEIGHT")"
TIMEOUT_MS="$(zmq_var "$CAMERA_KEY" "TIMEOUT_MS" || printf '%s' "5000")"
WARMUP_S="$(zmq_var "$CAMERA_KEY" "WARMUP_S" || printf '%s' "1")"

exec uv run python scripts/lerobot/diagnostics/preview_zmq.py \
  --server-address 127.0.0.1 \
  --port "$PORT" \
  --camera-name "$CAMERA_NAME" \
  --width "$WIDTH" \
  --height "$HEIGHT" \
  --warmup-s "$WARMUP_S" \
  --timeout-ms "$TIMEOUT_MS" \
  --window-name "LeRobot ${CAMERA_NAME} Preview"
