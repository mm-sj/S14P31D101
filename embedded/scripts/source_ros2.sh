#!/usr/bin/env bash

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  echo "이 스크립트는 실행이 아니라 source 해야 합니다."
  echo "예: source ./scripts/source_ros2.sh"
  exit 1
fi

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ROS_SETUP="/opt/ros/humble/setup.bash"
WS_SETUP="$ROOT_DIR/ros2_ws/install/setup.bash"

if [[ ! -f "$ROS_SETUP" ]]; then
  echo "ROS2 Humble이 설치되지 않았습니다: $ROS_SETUP"
  return 1
fi

export AMENT_TRACE_SETUP_FILES="${AMENT_TRACE_SETUP_FILES:-}"
# ROS setup 스크립트가 초기화되지 않은 변수를 참조할 수 있어 set -u 를 일시 해제
set +u
# shellcheck disable=SC1090
source "$ROS_SETUP"
set -u

if [[ -f "$WS_SETUP" ]]; then
  # shellcheck disable=SC1090
  source "$WS_SETUP"
fi

echo "ROS2 환경이 로드되었습니다."
echo "ROS_DISTRO=${ROS_DISTRO:-unset}"
