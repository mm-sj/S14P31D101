#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
ENV_FILE="$ROOT_DIR/config/lerobot/teleop.env"
cd "$ROOT_DIR"

# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/lib/common_env.sh"

echo "[4/5] 모터 응답 확인"
echo

declare -A CONFIGURED_LABELS=()
declare -a SUCCESS_PORTS=()
declare -A ASSIGNED_ROBOT_PORTS=()
declare -A ASSIGNED_TELEOP_PORTS=()
declare -a CANDIDATE_PORTS=()
declare -A SEEN_REALPATHS=()
declare -a ACTIVE_SIDES=()

PREFERRED_STABLE_PORTS=(
  /dev/so101_leader_left
  /dev/so101_leader_right
  /dev/so101_left
  /dev/so101_right
  /dev/so101_follower_left
  /dev/so101_follower_right
)

if [[ -f "$ENV_FILE" ]]; then
  # shellcheck disable=SC1090
  source "$ENV_FILE"
fi

register_label() {
  local port="$1"
  local label="$2"
  [[ -z "$port" ]] && return 0
  CONFIGURED_LABELS["$port"]="$label"
}

is_stable_arm_port() {
  local port="$1"
  [[ "$port" == /dev/so101_* ]]
}

default_label_for_port() {
  local port="$1"
  case "$port" in
    /dev/so101_left|/dev/so101_follower_left) printf 'stable left' ;;
    /dev/so101_leader_left) printf 'stable leader left' ;;
    /dev/so101_right|/dev/so101_follower_right) printf 'stable right' ;;
    /dev/so101_leader_right) printf 'stable leader right' ;;
    *) printf 'extra arm candidate' ;;
  esac
}

port_label() {
  local port="$1"
  if [[ -n "${CONFIGURED_LABELS[$port]:-}" ]]; then
    printf '%s' "${CONFIGURED_LABELS[$port]}"
  else
    default_label_for_port "$port"
  fi
}

add_candidate_port() {
  local port="$1"
  local realpath

  [[ -e "$port" ]] || return 0
  realpath="$(readlink -f "$port" 2>/dev/null || printf '%s' "$port")"
  [[ -n "$realpath" ]] || realpath="$port"

  if [[ -n "${SEEN_REALPATHS[$realpath]:-}" ]]; then
    return 0
  fi

  SEEN_REALPATHS["$realpath"]=1
  CANDIDATE_PORTS+=("$port")
}

confirm_overwrite_assignment() {
  local side="$1"
  local role="$2"
  local current_port="$3"
  local new_port="$4"
  local answer

  [[ -n "$current_port" ]] || return 0
  [[ "$current_port" == "$new_port" ]] && return 0

  read -r -p "${side} ${role}는 이미 ${current_port} 로 등록되어 있습니다. ${new_port} 로 바꿀까요? [y/N]: " answer
  [[ "$answer" == "y" || "$answer" == "Y" ]]
}

if declare -F arm_sides >/dev/null 2>&1; then
  while IFS= read -r side; do
    ACTIVE_SIDES+=("$side")
    register_label "$(side_var "$side" "ROBOT_PORT" || true)" "configured robot ${side}"
    register_label "$(side_var "$side" "TELEOP_PORT" || true)" "configured teleop ${side}"
  done < <(arm_sides || true)
else
  register_label "${ROBOT_PORT:-}" "configured robot"
  register_label "${TELEOP_PORT:-}" "configured teleop"
fi

found_any=false
for port in "${PREFERRED_STABLE_PORTS[@]}"; do
  add_candidate_port "$port"
done
for port in /dev/ttyACM* /dev/ttyUSB*; do
  add_candidate_port "$port"
done

for port in "${CANDIDATE_PORTS[@]}"; do
  found_any=true
  label="$(port_label "$port")"
  echo "[$label] $port"
  if uv run python scripts/lerobot/diagnostics/check_motors.py --port "$port" --label "$label"; then
    SUCCESS_PORTS+=("$port")
  fi
done

if [[ "$found_any" == false ]]; then
  echo "[판정]"
  echo "FAIL: 시리얼 arm 포트를 하나도 찾지 못했습니다."
  exit 1
fi

if [[ "${#SUCCESS_PORTS[@]}" -eq 0 ]]; then
  echo
  echo "[판정]"
  echo "FAIL: 연결된 포트는 보였지만 모터 1~6 응답이 확인된 arm 이 없습니다."
  exit 1
fi

stable_mapping_ready() {
  local side robot_port teleop_port

  [[ "${#ACTIVE_SIDES[@]}" -gt 0 ]] || return 1

  for side in "${ACTIVE_SIDES[@]}"; do
    robot_port="$(side_var "$side" "ROBOT_PORT" || true)"
    teleop_port="$(side_var "$side" "TELEOP_PORT" || true)"

    is_stable_arm_port "$robot_port" || return 1
    is_stable_arm_port "$teleop_port" || return 1
    [[ -e "$robot_port" ]] || return 1
    [[ -e "$teleop_port" ]] || return 1
  done

  return 0
}

echo
echo "[summary]"
for port in "${SUCCESS_PORTS[@]}"; do
  echo "- $(port_label "$port"): $port"
done

if stable_mapping_ready; then
  echo
  echo "[info] /dev/so101_* 안정 심링크 매핑이 이미 준비되어 있습니다."
  echo "[info] 이번 04 단계는 arm 응답 확인만 수행하고, 역할/side 재등록은 생략합니다."
  echo "[info] 예전 ttyACM 기반 임시 매핑을 다시 기록할 필요가 없습니다."
  echo
  echo "[판정]"
  echo "OK: 안정 심링크 기준 모터 응답 확인 완료"
  exit 0
fi

echo
read -r -p "응답이 확인된 arm 들을 포트별로 아주 작게 움직여 보고, 역할/side를 기록하겠습니다. 계속하려면 ENTER, 건너뛰려면 s 입력: " continue_or_skip
if [[ "$continue_or_skip" == "s" || "$continue_or_skip" == "S" ]]; then
  echo
  echo "[판정]"
  echo "OK: 모터 응답 확인만 수행했고, 포트별 흔들기/역할 등록은 건너뛰었습니다."
  exit 0
fi

for port in "${SUCCESS_PORTS[@]}"; do
  label="$(port_label "$port")"
  echo
  read -r -p "$label ($port) 를 작게 흔듭니다. 준비되면 ENTER: "
  uv run python scripts/lerobot/diagnostics/check_raw_motion.py --port "$port" --label "$label"

  while true; do
    read -r -p "이 arm 의 역할을 입력하세요 [f=follower, l=leader, s=skip]: " role
    case "$role" in
      f|F) role="f"; break ;;
      l|L) role="l"; break ;;
      s|S) role="s"; break ;;
      *) echo "f, l, s 중 하나를 입력하세요." ;;
    esac
  done

  if [[ "$role" == "s" ]]; then
    continue
  fi

  while true; do
    read -r -p "이 arm 은 어느 쪽입니까? [l=left, r=right, s=skip]: " side_input
    if [[ "$side_input" == "s" || "$side_input" == "S" ]]; then
      side=""
      break
    fi
    if side="$(normalize_side_input "$side_input" 2>/dev/null)"; then
      break
    fi
    echo "l, r, left, right, s 중 하나를 입력하세요."
  done

  [[ -z "${side:-}" ]] && continue

  if [[ "$role" == "f" ]]; then
    if ! confirm_overwrite_assignment "$side" "follower" "${ASSIGNED_ROBOT_PORTS[$side]:-}" "$port"; then
      echo "[skip] ${side} follower 등록을 유지합니다: ${ASSIGNED_ROBOT_PORTS[$side]}"
      continue
    fi
    ASSIGNED_ROBOT_PORTS["$side"]="$port"
  else
    if ! confirm_overwrite_assignment "$side" "leader" "${ASSIGNED_TELEOP_PORTS[$side]:-}" "$port"; then
      echo "[skip] ${side} leader 등록을 유지합니다: ${ASSIGNED_TELEOP_PORTS[$side]}"
      continue
    fi
    ASSIGNED_TELEOP_PORTS["$side"]="$port"
  fi
done

echo
echo "[side summary]"
SIDES=(left right)
COMPLETE_SIDES=()
for side in "${SIDES[@]}"; do
  robot_port="${ASSIGNED_ROBOT_PORTS[$side]:-<unset>}"
  teleop_port="${ASSIGNED_TELEOP_PORTS[$side]:-<unset>}"
  if [[ "$robot_port" == "<unset>" && "$teleop_port" == "<unset>" ]]; then
    continue
  fi
  echo "- ${side}: follower=${robot_port}, leader=${teleop_port}"
  if [[ "$robot_port" != "<unset>" && "$teleop_port" != "<unset>" ]]; then
    COMPLETE_SIDES+=("$side")
  fi
done

write_env_block() {
  local tmp_fpath
  local map_start map_end map_desc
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

  map_start="# >>> AUTO ARM MAP >>>"
  map_end="# <<< AUTO ARM MAP <<<"
  map_desc="# 이 블록은 ./scripts/lerobot/checks/04_check_motors.sh 가 생성/갱신합니다."
  if [[ "${#COMPLETE_SIDES[@]}" -gt 0 ]]; then
    local all_stable=true
    local side robot_port teleop_port
    for side in "${COMPLETE_SIDES[@]}"; do
      robot_port="${ASSIGNED_ROBOT_PORTS[$side]:-}"
      teleop_port="${ASSIGNED_TELEOP_PORTS[$side]:-}"
      if ! is_stable_arm_port "$robot_port" || ! is_stable_arm_port "$teleop_port"; then
        all_stable=false
        break
      fi
    done
    if [[ "$all_stable" == "true" ]]; then
      map_start="# >>> STABLE ARM MAP >>>"
      map_end="# <<< STABLE ARM MAP <<<"
      map_desc="# /dev/so101_* 안정 심링크 기준 포트 매핑입니다."
    fi
  fi

  {
    echo
    echo "$map_start"
    echo "$map_desc"
    echo "# 포트만 자동 갱신합니다. ARM_LEFT/RIGHT_*_ID 는 위쪽 수동 설정 값을 유지하세요."
    if [[ "${#COMPLETE_SIDES[@]}" -gt 0 ]]; then
      printf 'ARM_SIDES="'
      printf '%s' "${COMPLETE_SIDES[0]}"
      for side in "${COMPLETE_SIDES[@]:1}"; do
        printf ' %s' "$side"
      done
      printf '"\n'
    fi
    for side in left right; do
      robot_port="${ASSIGNED_ROBOT_PORTS[$side]:-}"
      teleop_port="${ASSIGNED_TELEOP_PORTS[$side]:-}"
      [[ -z "$robot_port" || -z "$teleop_port" ]] && continue
      echo "ARM_${side^^}_ROBOT_PORT=${robot_port}"
      echo "ARM_${side^^}_TELEOP_PORT=${teleop_port}"
    done
    echo "$map_end"
  } >> "$tmp_fpath"

  mv "$tmp_fpath" "$ENV_FILE"
}

if [[ "${#COMPLETE_SIDES[@]}" -gt 0 ]]; then
  echo
  read -r -p "완성된 side 정보를 teleop.env 에 반영할까요? [y/N]: " write_env
  if [[ "$write_env" == "y" || "$write_env" == "Y" ]]; then
    write_env_block
    echo "[done] teleop.env 에 AUTO ARM MAP 블록을 갱신했습니다."
  else
    echo "[warn] teleop.env 는 갱신하지 않았습니다. 이후 단계는 기존 teleop.env 의 PORT/ID 를 계속 사용합니다."
  fi
fi

echo
echo "[판정]"
echo "OK: 응답이 확인된 모든 arm 포트의 작은 동작 확인까지 완료되었습니다."
