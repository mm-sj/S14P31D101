#!/usr/bin/env bash

set -euo pipefail

echo "[groups]"
id -nG
echo

echo "[serial devices]"
ls -l /dev/ttyACM* /dev/ttyUSB* 2>/dev/null || echo "No serial devices found."
echo

echo "[camera devices]"
ls -l /dev/video* 2>/dev/null || echo "No video devices found."
echo

echo "[group check]"
if id -nG | grep -qw dialout; then
  echo "dialout: ok"
else
  echo "dialout: missing"
fi

if id -nG | grep -qw video; then
  echo "video: ok"
else
  echo "video: missing"
fi
echo

if command -v v4l2-ctl >/dev/null 2>&1; then
  echo "[v4l2-ctl --list-devices]"
  v4l2-ctl --list-devices || true
else
  echo "v4l2-ctl not found. Install v4l-utils if camera debugging needs it."
fi
