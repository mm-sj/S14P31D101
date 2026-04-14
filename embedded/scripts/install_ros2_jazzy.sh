#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

cat <<EOF
warning: ./scripts/install_ros2_jazzy.sh 는 더 이상 기본 설치 경로가 아닙니다.
warning: ROS2 Humble 기준 스크립트로 위임합니다.

권장 명령:
  ./scripts/install_ros2_humble.sh
EOF

exec "$ROOT_DIR/scripts/install_ros2_humble.sh" "$@"
