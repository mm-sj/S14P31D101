#!/usr/bin/env bash

set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"

RESULTS=()
HAS_FAILURE=0

run_check() {
  local name="$1"
  local script_path="$2"

  echo "==============================="
  echo "  $name"
  echo "==============================="

  if "$script_path"; then
    RESULTS+=("OK   $name")
  else
    RESULTS+=("FAIL $name")
    HAS_FAILURE=1
  fi
  echo
}

run_check "01 USB 장치" "$ROOT_DIR/scripts/lerobot/01_check_usb.sh"
run_check "02 포트 점유" "$ROOT_DIR/scripts/lerobot/02_check_port_owner.sh"
run_check "03 RealSense" "$ROOT_DIR/scripts/lerobot/03_check_realsense.sh"
run_check "04 모터 응답/동작" "$ROOT_DIR/scripts/lerobot/04_check_motors.sh"

echo "==============================="
echo "  05 ZMQ 스트림"
echo "==============================="
if START_PREVIEW=false "$ROOT_DIR/scripts/lerobot/05_check_zmq_streams.sh"; then
  RESULTS+=("OK   05 ZMQ 스트림")
else
  RESULTS+=("FAIL 05 ZMQ 스트림")
  HAS_FAILURE=1
fi
echo

echo "==============================="
echo "  최종 요약"
echo "==============================="
for result in "${RESULTS[@]}"; do
  echo "  $result"
done

exit "$HAS_FAILURE"
