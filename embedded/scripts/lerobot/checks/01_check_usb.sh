#!/usr/bin/env bash

set -euo pipefail

serial_found=0
camera_found=0
failures=0

echo "[1/5] 기본 USB / 권한 상태 확인"
echo

echo "[groups]"
id -nG
echo

echo "[serial devices]"
if compgen -G "/dev/ttyACM*" >/dev/null || compgen -G "/dev/ttyUSB*" >/dev/null; then
  serial_found=1
  ls -l /dev/ttyACM* /dev/ttyUSB* 2>/dev/null || true
else
  echo "No serial devices found."
  failures=$((failures + 1))
fi
echo

echo "[camera devices]"
if compgen -G "/dev/video*" >/dev/null; then
  camera_found=1
  ls -l /dev/video* 2>/dev/null || true
else
  echo "No video devices found."
  failures=$((failures + 1))
fi
echo

echo "[group check]"
if id -nG | grep -qw dialout; then
  echo "dialout: ok"
else
  echo "dialout: missing"
  failures=$((failures + 1))
fi

if id -nG | grep -qw video; then
  echo "video: ok"
else
  echo "video: missing"
  failures=$((failures + 1))
fi
echo

if command -v v4l2-ctl >/dev/null 2>&1; then
  echo "[v4l2-ctl --list-devices]"
  v4l2-ctl --list-devices || true
else
  echo "v4l2-ctl not found. Install v4l-utils if camera debugging needs it."
fi

echo
echo "[판정]"
if [[ "$failures" -eq 0 ]]; then
  echo "OK: 기본 USB/권한 상태가 정상입니다."
else
  echo "FAIL: 기본 USB/권한 상태에 문제가 있습니다."
  [[ "$serial_found" -eq 0 ]] && echo "- 시리얼 장치가 없습니다. 리더/팔로워 USB 연결을 확인하세요."
  [[ "$camera_found" -eq 0 ]] && echo "- 비디오 장치가 없습니다. RealSense/손목 카메라 연결을 확인하세요."
  id -nG | grep -qw dialout || echo "- 현재 사용자에 dialout 그룹 권한이 없습니다."
  id -nG | grep -qw video || echo "- 현재 사용자에 video 그룹 권한이 없습니다."
fi

exit "$failures"
