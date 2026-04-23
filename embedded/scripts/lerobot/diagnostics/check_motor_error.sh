#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
cd "$ROOT_DIR"

PORT="${1:-/dev/so101_left}"
MOTOR="${2:-gripper}"

if ! command -v uv >/dev/null 2>&1; then
  echo "uv command not found."
  exit 1
fi

echo "[diag] 사용법: $0 [PORT] [MOTOR_NAME]"
echo "[diag] 예: $0 /dev/so101_left gripper"
echo "[diag] 모터 이름: shoulder_pan, shoulder_lift, elbow_flex, wrist_flex, wrist_roll, gripper"
echo

uv run python scripts/lerobot/diagnostics/check_motor_error.py --port "$PORT" --motor "$MOTOR"
