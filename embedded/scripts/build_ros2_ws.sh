#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WS_DIR="$ROOT_DIR/ros2_ws"
SRC_DIR="$WS_DIR/src"
ROS_SETUP="/opt/ros/humble/setup.bash"

if [[ ! -f "$ROS_SETUP" ]]; then
  echo "ROS2 Humble setup 파일이 없습니다: $ROS_SETUP"
  echo "먼저 ./scripts/install_ros2_humble.sh 를 실행하세요."
  exit 1
fi

mkdir -p "$SRC_DIR"

# ROS setup 스크립트가 초기화되지 않은 변수를 참조할 수 있어 set -u 를 일시 해제
set +u
# shellcheck disable=SC1090
source "$ROS_SETUP"
set -u

cd "$WS_DIR"

if find "$SRC_DIR" -name package.xml -print -quit | grep -q .; then
  rosdep install --from-paths src --ignore-src -r -y
else
  echo "info: ros2_ws/src 안에 아직 ROS2 패키지가 없습니다. rosdep 단계는 건너뜁니다."
fi

colcon build --symlink-install "$@"

cat <<'EOF'
빌드가 끝났습니다.

다음 단계:
  source ./scripts/source_ros2.sh
  ros2 pkg list
EOF
