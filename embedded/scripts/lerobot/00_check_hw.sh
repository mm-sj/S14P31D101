#!/usr/bin/env bash

set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="$ROOT_DIR/config/lerobot/teleop.env"
cd "$ROOT_DIR"

# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/lib/common_env.sh"

RESULTS=()
HAS_FAILURE=0
CONFIGURED_SIDES=()

ensure_udev_rules() {
  local installer="$ROOT_DIR/scripts/lerobot/setup/install_udev_rules.sh"
  local answer

  if [[ ! -x "$installer" ]]; then
    echo "[hint] udev 룰 인스톨러를 찾을 수 없습니다: $installer"
    return 0
  fi

  if "$installer" --check >/dev/null 2>&1; then
    return 0
  fi

  echo "==============================="
  echo "  udev 룰 / 안정 심링크 점검"
  echo "==============================="
  echo "/dev/so101_* 안정 심링크가 없거나 룰 파일이 레포와 다릅니다."
  echo "한 번만 설치해 두면 ttyACM 번호가 바뀌어도 보드 식별이 깨지지 않습니다."
  read -r -p "지금 install_udev_rules.sh 를 실행할까요? (sudo 필요) [Y/n]: " answer
  if [[ "$answer" == "n" || "$answer" == "N" ]]; then
    RESULTS+=("SKIP udev 룰 설치")
    echo "[warn] /dev/ttyACM* 임시 경로로 진행합니다. 이후 단계에서 포트 매핑이 흔들릴 수 있습니다."
    echo
    return 0
  fi

  if "$installer"; then
    RESULTS+=("OK   udev 룰 설치")
  else
    RESULTS+=("FAIL udev 룰 설치")
    HAS_FAILURE=1
  fi
  echo
}

stable_port_for_side_role() {
  local role="$1"
  local side="$2"
  if [[ "$role" == "follower" ]]; then
    printf '/dev/so101_%s' "$side"
  else
    printf '/dev/so101_%s_%s' "$role" "$side"
  fi
}

rewrite_env_with_stable_ports() {
  local tmp_fpath side
  tmp_fpath="$(mktemp)"

  if [[ -f "$ENV_FILE" ]]; then
    awk '
      BEGIN {skip=0}
      /^# >>> AUTO ARM MAP >>>$/ {skip=1; next}
      /^# <<< AUTO ARM MAP <<</ {skip=0; next}
      /^# >>> STABLE ARM MAP >>>$/ {skip=1; next}
      /^# <<< STABLE ARM MAP <<</ {skip=0; next}
      skip==1 {next}
      /^[[:space:]]*ARM_SIDES=/ {next}
      /^[[:space:]]*ARM_(LEFT|RIGHT)_(ROBOT|TELEOP)_PORT=/ {next}
      {print}
    ' "$ENV_FILE" > "$tmp_fpath"
  fi

  {
    echo
    echo "# >>> STABLE ARM MAP >>>"
    echo "# /dev/so101_* 안정 심링크 기준 포트 매핑입니다."
    printf 'ARM_SIDES="'
    printf '%s' "${CONFIGURED_SIDES[0]}"
    for side in "${CONFIGURED_SIDES[@]:1}"; do
      printf ' %s' "$side"
    done
    printf '"\n'
    for side in "${CONFIGURED_SIDES[@]}"; do
      echo "ARM_${side^^}_ROBOT_PORT=$(stable_port_for_side_role follower "$side")"
      echo "ARM_${side^^}_TELEOP_PORT=$(stable_port_for_side_role leader "$side")"
    done
    echo "# <<< STABLE ARM MAP <<<"
  } >> "$tmp_fpath"

  mv "$tmp_fpath" "$ENV_FILE"
}

migrate_env_to_stable_ports() {
  local answer
  local side current_robot current_tele stable_robot stable_tele
  local -a proposed_lines=()

  refresh_side_config
  [[ -f "$ENV_FILE" ]] || return 0
  [[ "${#CONFIGURED_SIDES[@]}" -gt 0 ]] || return 0

  for side in "${CONFIGURED_SIDES[@]}"; do
    current_robot="$(side_var "$side" "ROBOT_PORT" || true)"
    current_tele="$(side_var "$side" "TELEOP_PORT" || true)"
    stable_robot="$(stable_port_for_side_role follower "$side")"
    stable_tele="$(stable_port_for_side_role leader "$side")"

    [[ -e "$stable_robot" && -e "$stable_tele" ]] || continue

    if [[ "$current_robot" != "$stable_robot" || "$current_tele" != "$stable_tele" ]]; then
      proposed_lines+=("${side}: follower ${current_robot:-<unset>} -> ${stable_robot}")
      proposed_lines+=("${side}: leader   ${current_tele:-<unset>} -> ${stable_tele}")
    fi
  done

  [[ "${#proposed_lines[@]}" -gt 0 ]] || return 0

  echo "==============================="
  echo "  teleop.env 안정 포트 마이그레이션"
  echo "==============================="
  echo "udev 안정 심링크가 준비되어 있으므로 teleop.env 의 포트를 /dev/so101_* 로 바꾸는 것이 맞습니다."
  echo "현재 변경 제안:"
  for side in "${proposed_lines[@]}"; do
    echo "  - $side"
  done
  read -r -p "지금 teleop.env 를 안정 심링크 기준으로 갱신할까요? [Y/n]: " answer
  if [[ "$answer" == "n" || "$answer" == "N" ]]; then
    RESULTS+=("SKIP teleop.env 안정 포트 마이그레이션")
    echo "[warn] teleop.env 가 아직 ttyACM 등을 가리키므로 이후 단계가 legacy 모드로 보일 수 있습니다."
    echo
    return 0
  fi

  rewrite_env_with_stable_ports
  refresh_side_config
  RESULTS+=("OK   teleop.env 안정 포트 마이그레이션")
  echo "[done] teleop.env 를 /dev/so101_* 안정 심링크 기준으로 갱신했습니다."
  echo
}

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

show_runtime_mapping() {
  local -a sides=()
  local side robot_port robot_id teleop_port teleop_id robot_status teleop_status

  refresh_side_config
  if [[ "${#CONFIGURED_SIDES[@]}" -gt 0 ]]; then
    sides=("${CONFIGURED_SIDES[@]}")
  else
    sides=(left right)
  fi

  echo "==============================="
  echo "  현재 teleop.env 매핑"
  echo "==============================="

  for side in "${sides[@]}"; do
    robot_port="$(side_var "$side" "ROBOT_PORT" || true)"
    robot_id="$(side_var "$side" "ROBOT_ID" || true)"
    teleop_port="$(side_var "$side" "TELEOP_PORT" || true)"
    teleop_id="$(side_var "$side" "TELEOP_ID" || true)"

    if [[ -z "$robot_port$robot_id$teleop_port$teleop_id" ]]; then
      continue
    fi

    robot_status="OK"
    teleop_status="OK"
    [[ -z "$robot_port" || -z "$robot_id" ]] && robot_status="WARN"
    [[ -z "$teleop_port" || -z "$teleop_id" ]] && teleop_status="WARN"

    echo "[${side}]"
    echo "  follower: port=${robot_port:-<unset>} id=${robot_id:-<unset>} (${robot_status})"
    echo "  leader:   port=${teleop_port:-<unset>} id=${teleop_id:-<unset>} (${teleop_status})"
  done
  echo
}

confirm_runtime_mapping() {
  local answer
  show_runtime_mapping
  echo "이후 재캘리브레이션/teleop 단계는 위 teleop.env 매핑을 사용합니다."
  echo "04 단계에서 새로 식별했더라도 teleop.env 저장을 건너뛰었다면 옛값이 그대로 쓰입니다."
  read -r -p "이 매핑으로 계속 진행할까요? [y/N]: " answer
  [[ "$answer" == "y" || "$answer" == "Y" ]]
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

run_optional_wrist_camera_mapping() {
  local answer
  local mapper="$ROOT_DIR/scripts/lerobot/diagnostics/identify_wrist_cameras.sh"

  echo "==============================="
  echo "  선택: 손목 카메라 left/right 확인"
  echo "==============================="
  echo "UVC 손목카메라 2대가 같은 serial 로 잡히면 자동 구분이 불가능합니다."
  echo "record 전에 현재 화면을 보고 wrist_left / wrist_right 를 teleop.env 에 기록합니다."
  read -r -p "지금 손목 카메라 left/right 확인을 진행할까요? [y/N]: " answer
  if [[ "$answer" != "y" && "$answer" != "Y" ]]; then
    RESULTS+=("SKIP 손목 카메라 left/right 확인")
    echo
    return 0
  fi

  if [[ ! -x "$mapper" ]]; then
    echo "[error] mapper 스크립트가 실행 가능하지 않습니다: $mapper"
    RESULTS+=("FAIL 손목 카메라 left/right 확인")
    HAS_FAILURE=1
    echo
    return 1
  fi

  if "$mapper" --write-env; then
    RESULTS+=("OK   손목 카메라 left/right 확인")
    refresh_side_config
  else
    RESULTS+=("FAIL 손목 카메라 left/right 확인")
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
    read -r -p "어느 포트에 연결된 모터를 등록할까요? (예: /dev/so101_left 또는 /dev/ttyACM0, 종료: s): " port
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
    bash "$ROOT_DIR/scripts/lerobot/recovery/register_motor_ids.sh"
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

    local -a cmd=(bash "$ROOT_DIR/scripts/lerobot/40_calibrate_side.sh")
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
  echo "[info] 서보 모터는 위치 유지에 에너지를 거의 쓰지 않습니다. 토크 유지를 권장합니다."
  read -r -p "모든 arm 토크를 해제할까요? [y/N]: " release_answer
  if [[ "$release_answer" != "y" && "$release_answer" != "Y" ]]; then
    RESULTS+=("SKIP 전체 토크 해제")
    echo
    return 0
  fi

  if bash "$ROOT_DIR/scripts/lerobot/90_release_all_torque.sh"; then
    RESULTS+=("OK   전체 토크 해제")
  else
    RESULTS+=("FAIL 전체 토크 해제")
    HAS_FAILURE=1
  fi
  echo
}

run_optional_force_move() {
  local answer port motor direction max_delta step dwell_s load_limit

  echo "==============================="
  echo "  선택: 잠긴 모터 풀기"
  echo "==============================="
  echo "특정 모터가 jam/stuck 상태면 raw position 명령을 조금씩 보내 풀어볼 수 있습니다."
  echo "예: elbow_flex(id=3), shoulder_pan(id=1), gripper(id=6)"
  read -r -p "지금 잠긴 모터 풀기(recovery)를 진행할까요? [y/N]: " answer
  if [[ "$answer" != "y" && "$answer" != "Y" ]]; then
    RESULTS+=("SKIP 잠긴 모터 풀기")
    echo
    return 0
  fi

  while true; do
    read -r -p "어느 포트? (예: /dev/so101_left, 종료: s): " port
    if [[ "$port" == "s" || "$port" == "S" ]]; then
      RESULTS+=("SKIP 잠긴 모터 풀기")
      echo
      return 0
    fi
    [[ -n "$port" ]] && break
    echo "포트를 입력하세요."
  done

  while true; do
    read -r -p "어느 모터? [shoulder_pan/shoulder_lift/elbow_flex/wrist_flex/wrist_roll/gripper, 종료: s]: " motor
    if [[ "$motor" == "s" || "$motor" == "S" ]]; then
      RESULTS+=("SKIP 잠긴 모터 풀기")
      echo
      return 0
    fi
    case "$motor" in
      shoulder_pan|shoulder_lift|elbow_flex|wrist_flex|wrist_roll|gripper) break ;;
      *) echo "유효한 모터 이름을 입력하세요." ;;
    esac
  done

  while true; do
    read -r -p "방향? [a=auto(기본), p=positive, n=negative, s=skip]: " direction
    [[ -z "$direction" ]] && direction="a"
    case "$direction" in
      a|A) direction="auto"; break ;;
      p|P) direction="positive"; break ;;
      n|N) direction="negative"; break ;;
      s|S)
        RESULTS+=("SKIP 잠긴 모터 풀기")
        echo
        return 0
        ;;
      *) echo "a, p, n, s 중 하나를 입력하세요." ;;
    esac
  done

  read -r -p "최대 raw 변위 [기본 1500]: " max_delta
  read -r -p "step 크기 [기본 50]: " step
  read -r -p "step 대기 시간 초 [기본 0.3]: " dwell_s
  read -r -p "부하 한계 %% [기본 40]: " load_limit

  max_delta="${max_delta:-1500}"
  step="${step:-50}"
  dwell_s="${dwell_s:-0.3}"
  load_limit="${load_limit:-40}"

  local -a cmd=(
    uv run python scripts/lerobot/recovery/force_move_motor.py
    --port "$port"
    --motor "$motor"
    --direction "$direction"
    --max-delta "$max_delta"
    --step "$step"
    --dwell-s "$dwell_s"
    --load-limit "$load_limit"
  )

  echo
  printf '[run]'
  printf ' %q' "${cmd[@]}"
  printf '\n\n'

  if "${cmd[@]}"; then
    RESULTS+=("OK   잠긴 모터 풀기 ${motor}")
  else
    RESULTS+=("FAIL 잠긴 모터 풀기 ${motor}")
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
      if bash "$ROOT_DIR/scripts/lerobot/recovery/set_gripper_direction.sh" \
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
    if TELEOP_CHECK_RELEASE_TORQUE_ON_EXIT=false "$ROOT_DIR/scripts/lerobot/checks/06_check_teleop.sh"; then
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

ensure_udev_rules
migrate_env_to_stable_ports

run_check "01 USB 장치" "$ROOT_DIR/scripts/lerobot/checks/01_check_usb.sh"
run_check "02 포트 점유" "$ROOT_DIR/scripts/lerobot/checks/02_check_port_owner.sh"
run_check "03 RealSense" "$ROOT_DIR/scripts/lerobot/checks/03_check_realsense.sh"
run_optional_wrist_camera_mapping
run_optional_motor_registration
run_check "04 모터 응답/동작" "$ROOT_DIR/scripts/lerobot/checks/04_check_motors.sh"
if ! confirm_runtime_mapping; then
  RESULTS+=("FAIL teleop.env 매핑 확인")
  HAS_FAILURE=1
  echo "[stop] teleop.env 매핑을 확인한 뒤 다시 진행하세요."
  echo
  echo "==============================="
  echo "  최종 요약"
  echo "==============================="
  for line in "${RESULTS[@]}"; do
    echo "  $line"
  done
  exit 1
fi
RESULTS+=("OK   teleop.env 매핑 확인")
echo

echo "==============================="
echo "  05 ZMQ 스트림"
echo "==============================="
if START_PREVIEW=false "$ROOT_DIR/scripts/lerobot/checks/05_check_zmq_streams.sh"; then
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
  if TELEOP_CHECK_RELEASE_TORQUE_ON_EXIT=false "$ROOT_DIR/scripts/lerobot/checks/06_check_teleop.sh"; then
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
run_optional_force_move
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
