#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
ENV_FILE="${LEROBOT_CAMERA_ENV:-$ROOT_DIR/config/lerobot/teleop.env}"
CAMERA_KEY="${1:-front}"

cd "$ROOT_DIR"

if [[ -f "$ENV_FILE" ]]; then
  # shellcheck disable=SC1090
  source "$ENV_FILE"
fi
# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/lib/common_env.sh"

CAMERA_KEY="$(normalize_camera_key "$CAMERA_KEY")"
KIND="$(zmq_var "$CAMERA_KEY" "KIND")"
CAMERA_NAME="$(zmq_var "$CAMERA_KEY" "CAMERA_NAME")"
PORT="$(zmq_var "$CAMERA_KEY" "PORT")"

case "$KIND" in
  realsense)
    SERIAL="$(zmq_var "$CAMERA_KEY" "SERIAL")"
    WIDTH="$(zmq_var "$CAMERA_KEY" "WIDTH")"
    HEIGHT="$(zmq_var "$CAMERA_KEY" "HEIGHT")"
    FPS="$(zmq_var "$CAMERA_KEY" "FPS")"
    JPEG_QUALITY="$(zmq_var "$CAMERA_KEY" "JPEG_QUALITY")"
    exec uv run python scripts/lerobot/relay/realsense_relay.py \
      --serial "$SERIAL" \
      --camera-name "$CAMERA_NAME" \
      --port "$PORT" \
      --width "$WIDTH" \
      --height "$HEIGHT" \
      --fps "$FPS" \
      --jpeg-quality "$JPEG_QUALITY"
    ;;
  opencv)
    DEVICE="$(zmq_var "$CAMERA_KEY" "DEVICE")"
    WIDTH="$(zmq_var "$CAMERA_KEY" "WIDTH")"
    HEIGHT="$(zmq_var "$CAMERA_KEY" "HEIGHT")"
    FPS="$(zmq_var "$CAMERA_KEY" "FPS")"
    JPEG_QUALITY="$(zmq_var "$CAMERA_KEY" "JPEG_QUALITY")"
    BACKEND="$(zmq_var "$CAMERA_KEY" "BACKEND")"
    FOURCC="$(zmq_var "$CAMERA_KEY" "FOURCC")"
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
    ;;
  *)
    echo "알 수 없는 ZMQ camera kind: $KIND (camera=$CAMERA_KEY)" >&2
    exit 2
    ;;
esac
