#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
cd "$ROOT_DIR"

DEVICE="${1:-${SIDE_CAMERA_DEVICE:-/dev/video0}}"
PORT="${2:-${SIDE_ZMQ_PORT:-5556}}"
CAMERA_NAME="${3:-${SIDE_ZMQ_CAMERA_NAME:-side}}"
WIDTH="${SIDE_RELAY_WIDTH:-640}"
HEIGHT="${SIDE_RELAY_HEIGHT:-480}"
FPS="${SIDE_RELAY_FPS:-30}"
JPEG_QUALITY="${SIDE_RELAY_JPEG_QUALITY:-80}"
BACKEND="${SIDE_RELAY_BACKEND:-200}"
FOURCC="${SIDE_RELAY_FOURCC:-MJPG}"

exec uv run python scripts/lerobot/relay/opencv_relay.py \
  --device "$DEVICE" \
  --camera-name "$CAMERA_NAME" \
  --port "$PORT" \
  --width "$WIDTH" \
  --height "$HEIGHT" \
  --fps "$FPS" \
  --jpeg-quality "$JPEG_QUALITY" \
  --backend "$BACKEND" \
  --fourcc "$FOURCC"
