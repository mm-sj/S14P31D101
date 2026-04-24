#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
cd "$ROOT_DIR"

PORT="${1:-${SIDE_ZMQ_PORT:-5556}}"
CAMERA_NAME="${2:-${SIDE_ZMQ_CAMERA_NAME:-side}}"

exec uv run python scripts/lerobot/diagnostics/preview_zmq.py \
  --server-address 127.0.0.1 \
  --port "$PORT" \
  --camera-name "$CAMERA_NAME" \
  --window-name "LeRobot ${CAMERA_NAME} Preview"
