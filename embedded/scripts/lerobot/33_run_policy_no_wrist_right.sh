#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DEFAULT_PROFILE="config/lerobot/eval_buds_left_o1_act_no_wrist_right_b16_20000_cs100_as25_lr5e5.env"

if [[ $# -eq 0 ]]; then
  set -- "$DEFAULT_PROFILE"
fi

export CAMERA_MODE=front_wrist_left
export AUX_CAMERA_ARM_ENABLE=false
export AUX_CAMERA_ARM_HOLD=false
export MANAGE_ZMQ_RELAYS=false
export EVAL_CAMERA_BACKEND=direct
export ROBOT_CAMERAS_DIRECT=

exec "$ROOT_DIR/scripts/lerobot/32_run_policy.sh" "$@"
