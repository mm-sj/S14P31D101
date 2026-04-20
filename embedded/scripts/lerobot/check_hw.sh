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

run_optional_recalibration() {
  local recalibrate_answer pair_num mode force_answer

  echo "==============================="
  echo "  선택: 재캘리브레이션"
  echo "==============================="
  echo "04 단계에서 pair/포트를 확인했다면, teleop 확인 전에 원하는 pair만 다시 calibration 할 수 있습니다."
  read -r -p "지금 재캘리브레이션을 진행할까요? [y/N]: " recalibrate_answer
  if [[ "$recalibrate_answer" != "y" && "$recalibrate_answer" != "Y" ]]; then
    RESULTS+=("SKIP 재캘리브레이션")
    echo
    return 0
  fi

  while true; do
    read -r -p "몇 번 pair를 재캘리브레이션할까요? (예: 1, 2 / 종료: s): " pair_num
    if [[ "$pair_num" == "s" || "$pair_num" == "S" ]]; then
      RESULTS+=("OK   재캘리브레이션(선택 수행)")
      echo
      return 0
    fi
    if [[ "$pair_num" =~ ^[1-9][0-9]*$ ]]; then
      break
    fi
    echo "1 이상의 정수 또는 s 를 입력하세요."
  done

  while true; do
    read -r -p "무엇을 다시 할까요? [l=leader, f=follower, b=both, s=skip]: " mode
    case "$mode" in
      l|f|b|s) break ;;
      *) echo "l, f, b, s 중 하나를 입력하세요." ;;
    esac
  done

  if [[ "$mode" == "s" ]]; then
    RESULTS+=("SKIP 재캘리브레이션")
    echo
    return 0
  fi

  read -r -p "기존 calibration 파일을 백업 후 강제로 새로 수행할까요? [y/N]: " force_answer

  local -a cmd=(bash "$ROOT_DIR/scripts/lerobot/calibrate_pair.sh")
  if [[ "$force_answer" == "y" || "$force_answer" == "Y" ]]; then
    cmd+=(--force)
  fi
  cmd+=(--pair "$pair_num")
  case "$mode" in
    l) cmd+=(--leader) ;;
    f) cmd+=(--follower) ;;
    b) cmd+=(--both) ;;
  esac

  echo
  printf '[run]'
  printf ' %q' "${cmd[@]}"
  printf '\n\n'

  if "${cmd[@]}"; then
    RESULTS+=("OK   재캘리브레이션")
  else
    RESULTS+=("FAIL 재캘리브레이션")
    HAS_FAILURE=1
  fi
  echo
}

run_release_torque() {
  local release_answer

  echo "==============================="
  echo "  마무리: 전체 토크 해제"
  echo "==============================="
  read -r -p "체크 종료 전에 모든 arm 토크를 해제할까요? [Y/n]: " release_answer
  if [[ "$release_answer" == "n" || "$release_answer" == "N" ]]; then
    RESULTS+=("SKIP 전체 토크 해제")
    echo
    return 0
  fi

  if bash "$ROOT_DIR/scripts/lerobot/release_all_torque.sh"; then
    RESULTS+=("OK   전체 토크 해제")
  else
    RESULTS+=("FAIL 전체 토크 해제")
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

run_optional_recalibration

echo "==============================="
echo "  06 teleop 추종 확인"
echo "==============================="
read -r -p "하드웨어 기본 점검 후 teleop 추종까지 바로 확인할까요? [y/N]: " run_teleop_check
if [[ "$run_teleop_check" == "y" || "$run_teleop_check" == "Y" ]]; then
  if "$ROOT_DIR/scripts/lerobot/06_check_teleop.sh"; then
    RESULTS+=("OK   06 teleop 추종 확인")
  else
    RESULTS+=("FAIL 06 teleop 추종 확인")
    HAS_FAILURE=1
  fi
else
  RESULTS+=("SKIP 06 teleop 추종 확인")
fi
echo

run_release_torque

echo "==============================="
echo "  최종 요약"
echo "==============================="
for result in "${RESULTS[@]}"; do
  echo "  $result"
done

exit "$HAS_FAILURE"
