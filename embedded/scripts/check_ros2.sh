#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ROS_SETUP="/opt/ros/humble/setup.bash"

if [[ -f "$ROS_SETUP" ]]; then
  export AMENT_TRACE_SETUP_FILES="${AMENT_TRACE_SETUP_FILES:-}"
  # shellcheck disable=SC1090
  source "$ROS_SETUP"
else
  echo "ROS2 Humble setup 파일이 없습니다: $ROS_SETUP"
  echo "먼저 ./scripts/install_ros2_humble.sh 를 실행하세요."
  exit 1
fi

echo "[commands]"
for cmd in ros2 colcon rosdep vcs; do
  printf "%s: " "$cmd"
  command -v "$cmd" || true
done
echo

echo "[environment]"
echo "ROS_VERSION=${ROS_VERSION:-unset}"
echo "ROS_DISTRO=${ROS_DISTRO:-unset}"
echo "AMENT_PREFIX_PATH=${AMENT_PREFIX_PATH:-unset}"
echo

echo "[workspace]"
if [[ -d "$ROOT_DIR/ros2_ws/src" ]]; then
  echo "ros2_ws/src: ok"
else
  echo "ros2_ws/src: missing"
fi
echo

echo "[ros2 doctor]"
if command -v ros2 >/dev/null 2>&1; then
  ros2 doctor || true
fi
