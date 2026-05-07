#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"

echo "[3/5] RealSense 인식 상태 확인"
echo

if ! command -v uv >/dev/null 2>&1; then
  echo "uv command not found."
  exit 1
fi

echo "[lerobot-find-cameras realsense]"
output_file="$(mktemp)"
uv run lerobot-find-cameras realsense 2>&1 | tee "$output_file" || true
camera_output="$(cat "$output_file")"
rm -f "$output_file"
echo

if command -v lsusb >/dev/null 2>&1; then
  echo "[lsusb -t]"
  lsusb_output="$(lsusb -t 2>&1 || true)"
  printf '%s\n' "$lsusb_output"
else
  echo "lsusb not found."
fi

echo
echo "[판정]"
if [[ "$camera_output" != *"Intel RealSense"* ]]; then
  echo "FAIL: RealSense 카메라가 탐지되지 않았습니다."
  echo "다음 확인:"
  echo "- 케이블이 꽂혀 있는지"
  echo "- USB 3.0 포트인지"
  echo "- 다른 프로세스가 점유 중인지"
  exit 1
fi

if [[ "$camera_output" == *"Usb type descriptor: 2."* ]]; then
  echo "WARN: RealSense 가 USB 2.x 로 잡혔습니다."
  echo "다음 확인:"
  echo "- USB 3.0 케이블인지"
  echo "- 허브 말고 본체 포트에 직결했는지"
  echo "- lsusb -t 에서 5000M/10000M 으로 보이는지"
elif [[ "$camera_output" == *"Usb type descriptor: 3."* ]]; then
  echo "OK: RealSense 가 USB 3.x 로 인식되었습니다."
else
  echo "INFO: RealSense 는 탐지됐지만 USB 타입 판정은 명확하지 않습니다. 위 로그를 같이 확인하세요."
fi
