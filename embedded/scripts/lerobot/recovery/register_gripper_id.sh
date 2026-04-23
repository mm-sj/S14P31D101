#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
cd "$ROOT_DIR"

PORT="${1:-}"
NEW_ID="${2:-6}"

if [[ -z "$PORT" ]]; then
  echo "사용법:"
  echo "  ./scripts/lerobot/recovery/register_gripper_id.sh <port> [new_id]"
  echo
  echo "예시:"
  echo "  ./scripts/lerobot/recovery/register_gripper_id.sh /dev/so101_left"
  echo "  ./scripts/lerobot/recovery/register_gripper_id.sh /dev/so101_left 6"
  echo
  echo "주의: 새 그리퍼 모터 하나만 단독으로 연결한 상태에서 실행하세요."
  exit 1
fi

exec uv run python scripts/lerobot/recovery/register_single_motor_id.py \
  --port "$PORT" \
  --new-id "$NEW_ID"
