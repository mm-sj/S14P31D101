#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"

SIDE="${1:-${ARM_SIDE:-right}}"
MOTORS="${2:-gripper}"
INTERVAL_S="${3:-0.2}"

echo "[diag] teleop motor diagnostics"
echo "  side   : $SIDE"
echo "  motors : $MOTORS"
echo "  every  : ${INTERVAL_S}s"
echo
echo "사용법:"
echo "  $0 [left|right] [motor|all|motor1,motor2] [interval_s]"
echo "예:"
echo "  $0 right gripper"
echo "  $0 right all 0.5"
echo

ARM_SIDE="$SIDE" \
SO101_TELEOP_DIAG_ENABLE=true \
SO101_TELEOP_DIAG_MOTORS="$MOTORS" \
SO101_TELEOP_DIAG_INTERVAL_S="$INTERVAL_S" \
"$ROOT_DIR/scripts/lerobot/10_run_teleop.sh"
