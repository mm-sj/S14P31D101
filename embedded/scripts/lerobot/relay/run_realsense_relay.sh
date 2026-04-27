#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
cd "$ROOT_DIR"

SERIAL="${1:-${REALSENSE_SERIAL:-auto}}"
PORT="${2:-5555}"
CAMERA_NAME="${3:-front}"
WIDTH="${REALSENSE_RELAY_WIDTH:-640}"
HEIGHT="${REALSENSE_RELAY_HEIGHT:-480}"
FPS="${REALSENSE_RELAY_FPS:-15}"
JPEG_QUALITY="${REALSENSE_RELAY_JPEG_QUALITY:-80}"

exec uv run python scripts/lerobot/relay/realsense_relay.py \
  --serial "$SERIAL" \
  --camera-name "$CAMERA_NAME" \
  --port "$PORT" \
  --width "$WIDTH" \
  --height "$HEIGHT" \
  --fps "$FPS" \
  --jpeg-quality "$JPEG_QUALITY"
