#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

# Left-arm collection profile:
# - active robot/leader side: left only
# - camera features: front + wrist_left only
# - right follower: move to rest, then keep torque and release the port
# - no record prep wiggle
export ARM_SIDE=left
export SESSION_ARM_SIDE=left
export RECORD_FIXED_ARM_SIDE=true

export CAMERA_MODE=front_wrist_left
export RECORD_CAMERA_BACKEND="${RECORD_CAMERA_BACKEND:-direct}"
export DISPLAY_DATA=true
export RECORD_WITH_PREVIEW=false
export START_PREVIEW=false

export AUX_CAMERA_ARM_ENABLE="${AUX_CAMERA_ARM_ENABLE:-true}"
export AUX_CAMERA_ARM_SIDE="${AUX_CAMERA_ARM_SIDE:-right}"
export AUX_CAMERA_ARM_POSE_MODE="${AUX_CAMERA_ARM_POSE_MODE:-rest}"
export AUX_CAMERA_ARM_HOLD="${AUX_CAMERA_ARM_HOLD:-false}"

export REST_WIGGLE_ENABLED=false

if [[ -z "${SESSION_NOTES:-}" ]]; then
  export SESSION_NOTES="left arm only, camera_mode=front_wrist_left, right follower rest, no wrist_right camera"
fi

exec "$ROOT_DIR/scripts/lerobot/23_record_task_session.sh" "$@"
