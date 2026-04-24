#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="$ROOT_DIR/config/lerobot/teleop.env"
cd "$ROOT_DIR"

# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/common_env.sh"

echo "[4/5] 모터 응답 확인"
echo

declare -A CONFIGURED_LABELS=()
declare -a SUCCESS_PORTS=()
declare -A ASSIGNED_ROBOT_PORTS=()
declare -A ASSIGNED_TELEOP_PORTS=()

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

if declare -F arm_sides >/dev/null 2>&1; then
  while IFS= read -r side; do
    register_label "$(side_var "$side" "ROBOT_PORT" || true)" "configured robot ${side}"
    register_label "$(side_var "$side" "TELEOP_PORT" || true)" "configured teleop ${side}"
  done < <(arm_sides || true)
else
  register_label "${ROBOT_PORT:-}" "configured robot"
  register_label "${TELEOP_PORT:-}" "configured teleop"
fi

found_any=false
for port in /dev/ttyACM* /dev/ttyUSB*; do
  [[ -e "$port" ]] || continue
  found_any=true
  label="${CONFIGURED_LABELS[$port]:-extra arm candidate}"
  echo "[$label] $port"
  if uv run python scripts/lerobot/check_motors.py --port "$port" --label "$label"; then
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

echo
echo "[summary]"
for port in "${SUCCESS_PORTS[@]}"; do
  echo "- ${CONFIGURED_LABELS[$port]:-extra arm candidate}: $port"
done

echo
read -r -p "응답이 확인된 arm 들을 포트별로 아주 작게 움직여 보고, 역할/side를 기록하겠습니다. 계속하려면 ENTER, 건너뛰려면 s 입력: " continue_or_skip
if [[ "$continue_or_skip" == "s" || "$continue_or_skip" == "S" ]]; then
  echo
  echo "[판정]"
  echo "OK: 모터 응답 확인만 수행했고, 포트별 흔들기/역할 등록은 건너뛰었습니다."
  exit 0
fi

for port in "${SUCCESS_PORTS[@]}"; do
  label="${CONFIGURED_LABELS[$port]:-extra arm candidate}"
  echo
  read -r -p "$label ($port) 를 작게 흔듭니다. 준비되면 ENTER: "
  uv run python scripts/lerobot/check_raw_motion.py --port "$port" --label "$label"

  while true; do
    read -r -p "이 arm 의 역할을 입력하세요 [f=follower, l=leader, s=skip]: " role
    case "$role" in
      f|l|s) break ;;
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
    ASSIGNED_ROBOT_PORTS["$side"]="$port"
  else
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
  echo "- ${side}: robot=${robot_port}, teleop=${teleop_port}"
  if [[ "$robot_port" != "<unset>" && "$teleop_port" != "<unset>" ]]; then
    COMPLETE_SIDES+=("$side")
  fi
done

write_env_block() {
  local tmp_fpath
  tmp_fpath="$(mktemp)"
  if [[ -f "$ENV_FILE" ]]; then
    awk '
      BEGIN {skip=0}
      /^# >>> AUTO ARM MAP >>>$/ {skip=1; next}
      /^# <<< AUTO ARM MAP <<</ {skip=0; next}
      skip==0 {print}
    ' "$ENV_FILE" > "$tmp_fpath"
  fi

  {
    echo
    echo "# >>> AUTO ARM MAP >>>"
    echo "# 이 블록은 ./scripts/lerobot/04_check_motors.sh 가 생성/갱신합니다."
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
    echo "# <<< AUTO ARM MAP <<<"
  } >> "$tmp_fpath"

  mv "$tmp_fpath" "$ENV_FILE"
}

if [[ "${#COMPLETE_SIDES[@]}" -gt 0 ]]; then
  echo
  read -r -p "완성된 side 정보를 teleop.env 에 반영할까요? [y/N]: " write_env
  if [[ "$write_env" == "y" || "$write_env" == "Y" ]]; then
    write_env_block
    echo "[done] teleop.env 에 AUTO ARM MAP 블록을 갱신했습니다."
  fi
fi

echo
echo "[판정]"
echo "OK: 응답이 확인된 모든 arm 포트의 작은 동작 확인까지 완료되었습니다."
