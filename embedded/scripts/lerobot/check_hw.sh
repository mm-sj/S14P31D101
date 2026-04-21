#!/usr/bin/env bash

set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="$ROOT_DIR/config/lerobot/teleop.env"
cd "$ROOT_DIR"

# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/common_env.sh"

RESULTS=()
HAS_FAILURE=0
CONFIGURED_SIDES=()

refresh_side_config() {
  CONFIGURED_SIDES=()
  if [[ -f "$ENV_FILE" ]]; then
    # shellcheck disable=SC1090
    source "$ENV_FILE"
    mapfile -t CONFIGURED_SIDES < <(arm_sides || true)
  fi
}

sides_for_prompt() {
  if [[ "${#CONFIGURED_SIDES[@]}" -gt 0 ]]; then
    printf '%s\n' "${CONFIGURED_SIDES[@]}"
    return 0
  fi
  printf 'left\nright\n'
}

parse_side_input_list() {
  local raw="$1"
  local -a out=()
  local token side

  if [[ "$raw" == "all" || "$raw" == "ALL" ]]; then
    mapfile -t out < <(sides_for_prompt)
  else
    IFS=',' read -r -a tokens <<< "$raw"
    for token in "${tokens[@]}"; do
      token="$(echo "$token" | xargs)"
      side="$(normalize_side_input "$token" 2>/dev/null)" || return 1
      out+=("$side")
    done
  fi

  printf '%s\n' "${out[@]}"
}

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

run_optional_motor_registration() {
  local answer port target_ids

  echo "==============================="
  echo "  선택: 모터 ID 등록"
  echo "==============================="
  echo "새 모터가 왔거나 일부 모터 ID만 다시 잡아야 하면 여기서 진행할 수 있습니다."
  echo "예: 그리퍼만 6번, 또는 1,3,5 처럼 일부만 등록"
  read -r -p "지금 모터 ID 등록을 진행할까요? [y/N/s]: " answer
  if [[ "$answer" == "s" || "$answer" == "S" || "$answer" == "n" || "$answer" == "N" || -z "$answer" ]]; then
    RESULTS+=("SKIP 모터 ID 등록")
    echo
    return 0
  fi
  if [[ "$answer" != "y" && "$answer" != "Y" ]]; then
    echo "y, n, s 중 하나를 입력하세요."
    RESULTS+=("SKIP 모터 ID 등록")
    echo
    return 0
  fi

  while true; do
    read -r -p "어느 포트에 연결된 모터를 등록할까요? (예: /dev/ttyACM0, 종료: s): " port
    if [[ "$port" == "s" || "$port" == "S" ]]; then
      RESULTS+=("SKIP 모터 ID 등록")
      echo
      return 0
    fi
    if [[ -n "$port" ]]; then
      break
    fi
    echo "포트를 입력하세요."
  done

  while true; do
    read -r -p "등록할 target ID 목록을 입력하세요 (예: 6 또는 1,3,5 / 전체: 1,2,3,4,5,6 / 종료: s): " target_ids
    if [[ "$target_ids" == "s" || "$target_ids" == "S" ]]; then
      RESULTS+=("SKIP 모터 ID 등록")
      echo
      return 0
    fi
    if [[ "$target_ids" =~ ^[0-9]+([[:space:]]*,[[:space:]]*[0-9]+)*$ ]]; then
      break
    fi
    echo "쉼표로 구분된 숫자 목록으로 입력하세요. 예: 6 또는 1,3,5"
  done

  local -a cmd=(
    bash "$ROOT_DIR/scripts/lerobot/register_motor_ids.sh"
    --port "$port"
    --target-ids "$target_ids"
  )

  echo
  printf '[run]'
  printf ' %q' "${cmd[@]}"
  printf '\n\n'

  if "${cmd[@]}"; then
    RESULTS+=("OK   모터 ID 등록")
  else
    RESULTS+=("FAIL 모터 ID 등록")
    HAS_FAILURE=1
  fi
  echo
}

run_optional_recalibration() {
  local recalibrate_answer side_input mode force_answer
  local -a side_list=()

  refresh_side_config

  echo "==============================="
  echo "  선택: 재캘리브레이션"
  echo "==============================="
  echo "04 단계에서 side/포트를 확인했다면, teleop 확인 전에 원하는 side만 다시 calibration 할 수 있습니다."
  read -r -p "지금 재캘리브레이션을 진행할까요? [y/N]: " recalibrate_answer
  if [[ "$recalibrate_answer" != "y" && "$recalibrate_answer" != "Y" ]]; then
    RESULTS+=("SKIP 재캘리브레이션")
    echo
    return 0
  fi

  while true; do
    read -r -p "어떤 side를 재캘리브레이션할까요? (예: left / left,right / all / 종료: s): " side_input
    if [[ "$side_input" == "s" || "$side_input" == "S" ]]; then
      RESULTS+=("OK   재캘리브레이션(선택 수행)")
      echo
      return 0
    fi

    if mapfile -t side_list < <(parse_side_input_list "$side_input" 2>/dev/null); then
      [[ "${#side_list[@]}" -gt 0 ]] && break
    fi
    echo "예: left / right / left,right / all / s 중 하나를 입력하세요."
  done

  while true; do
    read -r -p "무엇을 다시 할까요? [l=leader, f=follower, b=both(leader+follower), s=skip]: " mode
    case "$mode" in
      l|L) mode=l; break ;;
      f|F) mode=f; break ;;
      b|B) mode=b; break ;;
      s|S) mode=s; break ;;
      *) echo "l, f, b, s 중 하나를 입력하세요." ;;
    esac
  done

  if [[ "$mode" == "s" ]]; then
    RESULTS+=("SKIP 재캘리브레이션")
    echo
    return 0
  fi

  read -r -p "기존 calibration 파일을 백업 후 강제로 새로 수행할까요? [y/N]: " force_answer

  for side in "${side_list[@]}"; do
    echo
    echo "▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓"
    case "$mode" in
      l) echo "▓  >>> 캘리브레이션 시작: ${side} / LEADER 만 <<<" ;;
      f) echo "▓  >>> 캘리브레이션 시작: ${side} / FOLLOWER 만 <<<" ;;
      b) echo "▓  >>> 캘리브레이션 시작: ${side} / LEADER + FOLLOWER <<<" ;;
    esac
    echo "▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓"
    echo

    local -a cmd=(bash "$ROOT_DIR/scripts/lerobot/calibrate_side.sh")
    if [[ "$force_answer" == "y" || "$force_answer" == "Y" ]]; then
      cmd+=(--force)
    fi
    cmd+=(--side "$side")
    case "$mode" in
      l) cmd+=(--leader) ;;
      f) cmd+=(--follower) ;;
      b) cmd+=(--both) ;;
    esac

    printf '[run]'
    printf ' %q' "${cmd[@]}"
    printf '\n\n'

    if "${cmd[@]}"; then
      RESULTS+=("OK   재캘리브레이션 ${side}/${mode}")
    else
      RESULTS+=("FAIL 재캘리브레이션 ${side}/${mode}")
      HAS_FAILURE=1
    fi
  done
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

run_optional_gripper_flip() {
  local answer side_input role mode
  local -a side_list=()

  refresh_side_config

  echo "==============================="
  echo "  선택: 그리퍼 방향 반전"
  echo "==============================="
  echo "teleop 추종 시 그리퍼 방향이 반대면 (예: leader 잡는데 follower 펴짐)"
  echo "여기서 calibration JSON 의 drive_mode 만 0↔1 로 토글합니다."
  read -r -p "그리퍼 방향 반전이 필요한 side 가 있나요? [y/N]: " answer
  if [[ "$answer" != "y" && "$answer" != "Y" ]]; then
    RESULTS+=("SKIP 그리퍼 방향 반전")
    echo
    return 0
  fi

  while true; do
    read -r -p "어느 side? (예: left / left,right / all / 끝내기: s) [기본: all]: " side_input
    [[ -z "$side_input" ]] && side_input="all"
    [[ "$side_input" == "s" || "$side_input" == "S" ]] && break
    if mapfile -t side_list < <(parse_side_input_list "$side_input" 2>/dev/null); then
      [[ "${#side_list[@]}" -gt 0 ]] || continue
    else
      echo "left / right / left,right / all / s 중 하나"
      continue
    fi

    while true; do
      read -r -p "어느 쪽 그리퍼? [b=both(기본), l=leader, f=follower, s=skip]: " role
      [[ -z "$role" ]] && role="b"
      case "$role" in
        l|L) role=leader; break ;;
        f|F) role=follower; break ;;
        b|B) role=both; break ;;
        s|S) role=skip; break ;;
        *) echo "b, l, f, s 중 하나" ;;
      esac
    done
    [[ "$role" == "skip" ]] && continue

    while true; do
      read -r -p "방향: [i=invert(반전, 기본), n=normal(원복), s=skip]: " mode
      [[ -z "$mode" ]] && mode="i"
      case "$mode" in
        i|I) mode=invert; break ;;
        n|N) mode=normal; break ;;
        s|S) mode=skip; break ;;
        *) echo "i, n, s 중 하나" ;;
      esac
    done
    [[ "$mode" == "skip" ]] && continue

    for side in "${side_list[@]}"; do
      echo
      echo "▶ ${side} / ${role} / ${mode} 적용 중..."
      if bash "$ROOT_DIR/scripts/lerobot/set_gripper_direction.sh" \
          --side "$side" --role "$role" --mode "$mode"; then
        RESULTS+=("OK   그리퍼 방향 ${side}/${role}/${mode}")
      else
        RESULTS+=("FAIL 그리퍼 방향 ${side}/${role}/${mode}")
        HAS_FAILURE=1
      fi
    done
    echo
  done

  read -r -p "방향 반전 후 teleop 다시 확인할까요? [y/N]: " answer
  if [[ "$answer" == "y" || "$answer" == "Y" ]]; then
    if "$ROOT_DIR/scripts/lerobot/06_check_teleop.sh"; then
      RESULTS+=("OK   teleop 재확인")
    else
      RESULTS+=("FAIL teleop 재확인")
      HAS_FAILURE=1
    fi
  fi
  echo

  read -r -p "이어서 양팔 캘리브레이션을 다시 할까요? [y/N]: " answer
  if [[ "$answer" == "y" || "$answer" == "Y" ]]; then
    run_optional_recalibration
  fi
}

refresh_side_config

run_check "01 USB 장치" "$ROOT_DIR/scripts/lerobot/01_check_usb.sh"
run_check "02 포트 점유" "$ROOT_DIR/scripts/lerobot/02_check_port_owner.sh"
run_check "03 RealSense" "$ROOT_DIR/scripts/lerobot/03_check_realsense.sh"
run_optional_motor_registration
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

run_optional_gripper_flip
run_release_torque

echo "==============================="
echo "  최종 요약"
echo "==============================="
for line in "${RESULTS[@]}"; do
  echo "  $line"
done

if [[ "$HAS_FAILURE" -eq 0 ]]; then
  exit 0
fi
exit 1
