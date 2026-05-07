#!/usr/bin/env bash

set -euo pipefail

if [[ -r /etc/os-release ]]; then
  # shellcheck disable=SC1091
  source /etc/os-release
  if [[ "${ID:-}" != "ubuntu" || "${VERSION_CODENAME:-}" != "jammy" ]]; then
    echo "이 스크립트는 Ubuntu 22.04 (jammy) + ROS2 Humble 전용입니다."
    echo "현재 감지: ${PRETTY_NAME:-unknown}"
    echo "잘못된 저장소/패키지 설정을 막기 위해 설치를 중단합니다."
    exit 1
  fi
fi

ROS_VARIANT="${ROS_HUMBLE_VARIANT:-desktop}"
case "$ROS_VARIANT" in
  desktop)
    ROS_PACKAGE="ros-humble-desktop"
    ;;
  ros-base)
    ROS_PACKAGE="ros-humble-ros-base"
    ;;
  *)
    echo "지원하지 않는 ROS_HUMBLE_VARIANT 값입니다: $ROS_VARIANT"
    echo "허용 값: desktop, ros-base"
    exit 1
    ;;
esac

echo "[1/6] UTF-8 locale 준비"
sudo apt update
sudo apt install -y locales
sudo locale-gen en_US en_US.UTF-8
sudo update-locale LC_ALL=en_US.UTF-8 LANG=en_US.UTF-8
export LANG=en_US.UTF-8

echo "[2/6] universe 저장소 활성화"
sudo apt install -y software-properties-common curl
sudo add-apt-repository -y universe
sudo apt update

echo "[3/6] ROS apt source 패키지 설치"
ROS_APT_SOURCE_VERSION="$(
  curl -s https://api.github.com/repos/ros-infrastructure/ros-apt-source/releases/latest |
    grep -F '"tag_name"' |
    awk -F'"' '{print $4}'
)"

if [[ -z "$ROS_APT_SOURCE_VERSION" ]]; then
  echo "ROS apt source 최신 릴리스 버전을 가져오지 못했습니다."
  exit 1
fi

ROS_APT_SOURCE_DEB="/tmp/ros2-apt-source.deb"
curl -L -o "$ROS_APT_SOURCE_DEB" \
  "https://github.com/ros-infrastructure/ros-apt-source/releases/download/${ROS_APT_SOURCE_VERSION}/ros2-apt-source_${ROS_APT_SOURCE_VERSION}.${VERSION_CODENAME}_all.deb"

sudo dpkg -i "$ROS_APT_SOURCE_DEB"
sudo apt update

echo "[4/6] ROS2 Humble 패키지 설치: $ROS_PACKAGE"
sudo apt install -y "$ROS_PACKAGE"

echo "[5/6] 개발 도구 설치"
sudo apt install -y ros-dev-tools python3-colcon-common-extensions python3-vcstool python3-rosdep

echo "[6/6] rosdep 초기화"
if ! sudo rosdep init 2>/dev/null; then
  echo "info: rosdep init 은 이미 완료되었거나 건너뛸 수 있는 상태입니다."
fi
rosdep update || true

cat <<EOF
ROS2 Humble 설치가 끝났습니다.

다음 단계:
  python3 --version   # 권장: 3.10
  source /opt/ros/humble/setup.bash
  ./scripts/check_ros2.sh
  cp config/lerobot/teleop.env.example config/lerobot/teleop.env
  ./scripts/lerobot/00_check_hw.sh

설치 기준:
  Jetson Orin Nano target / Ubuntu 22.04 / ROS2 Humble / 패키지: $ROS_PACKAGE
공식 문서:
  https://docs.ros.org/en/humble/Installation/Ubuntu-Install-Debs.html
EOF
