#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
ENV_FILE="$ROOT_DIR/config/lerobot/teleop.env"
failures=0
owner_tool_found=0

echo "[2/5] 포트 점유 상태 확인"
echo

CONFIGURED_PORTS=()

if [[ -f "$ENV_FILE" ]]; then
  # shellcheck disable=SC1090
  source "$ENV_FILE"
  # shellcheck disable=SC1091
  source "$ROOT_DIR/scripts/lerobot/lib/common_env.sh"

  echo "[configured ports]"
  while IFS= read -r side; do
    robot_var="$(side_var_name "$side" "ROBOT_PORT")"
    teleop_var="$(side_var_name "$side" "TELEOP_PORT")"
    robot_port="$(side_var "$side" "ROBOT_PORT" || true)"
    teleop_port="$(side_var "$side" "TELEOP_PORT" || true)"
    echo "${robot_var}=${robot_port:-<unset>}"
    echo "${teleop_var}=${teleop_port:-<unset>}"
    CONFIGURED_PORTS+=("$robot_port" "$teleop_port")
  done < <(arm_sides || true)

  if [[ "${#CONFIGURED_PORTS[@]}" -eq 0 ]]; then
    echo "ROBOT_PORT=${ROBOT_PORT:-<unset>}"
    echo "TELEOP_PORT=${TELEOP_PORT:-<unset>}"
    CONFIGURED_PORTS+=("${ROBOT_PORT:-}" "${TELEOP_PORT:-}")
  fi
  echo
fi

if command -v lsof >/dev/null 2>&1 || command -v fuser >/dev/null 2>&1; then
  owner_tool_found=1
fi

show_owner() {
  local device="$1"
  if [[ ! -e "$device" ]]; then
    echo "$device: not found"
    return 0
  fi

  echo "[$device]"
  if command -v lsof >/dev/null 2>&1; then
    # -w: 다른 사용자의 FUSE FS(xdg-document-portal 등) stat 실패 경고 억제.
    lsof -w "$device" || true
  elif command -v fuser >/dev/null 2>&1; then
    fuser -v "$device" || true
  else
    echo "lsof/fuser not found. install one of them for port owner inspection."
  fi
  echo
}

device_is_busy() {
  local device="$1"
  if [[ ! -e "$device" ]]; then
    return 1
  fi

  if command -v lsof >/dev/null 2>&1; then
    lsof "$device" >/dev/null 2>&1
    return $?
  fi

  if command -v fuser >/dev/null 2>&1; then
    fuser "$device" >/dev/null 2>&1
    return $?
  fi

  return 1
}

found_any=false
for device in /dev/ttyACM* /dev/ttyUSB*; do
  if [[ -e "$device" ]]; then
    found_any=true
    show_owner "$device"
  fi
done

if [[ "$found_any" == false ]]; then
  echo "No serial devices found."
  failures=$((failures + 1))
fi

if [[ "$owner_tool_found" -eq 0 ]]; then
  echo
  echo "[판정]"
  echo "FAIL: lsof/fuser 가 없어 포트 점유 상태를 판정할 수 없습니다."
  exit 1
fi

for required_port in "${CONFIGURED_PORTS[@]:-}"; do
  [[ -z "$required_port" ]] && continue
  if [[ ! -e "$required_port" ]]; then
    failures=$((failures + 1))
  elif device_is_busy "$required_port"; then
    failures=$((failures + 1))
  fi
done

echo
echo "[판정]"
if [[ "$failures" -eq 0 ]]; then
  echo "OK: 설정된 포트가 존재하고 현재 점유되지 않았습니다."
else
  echo "FAIL: 포트 설정 또는 점유 상태에 문제가 있습니다."
  if [[ -f "$ENV_FILE" ]]; then
    while IFS= read -r side; do
      robot_var="$(side_var_name "$side" "ROBOT_PORT")"
      teleop_var="$(side_var_name "$side" "TELEOP_PORT")"
      robot_port="$(side_var "$side" "ROBOT_PORT" || true)"
      teleop_port="$(side_var "$side" "TELEOP_PORT" || true)"
      [[ -z "$robot_port" ]] && echo "- ${robot_var} 가 설정되지 않았습니다."
      [[ -z "$teleop_port" ]] && echo "- ${teleop_var} 가 설정되지 않았습니다."

      for named_var in "$robot_var" "$teleop_var"; do
        value="${!named_var:-}"
        if [[ -z "$value" ]]; then
          legacy_side="${side}"
          if [[ "$named_var" == "$robot_var" ]]; then
            value="$(side_var "$legacy_side" "ROBOT_PORT" || true)"
          else
            value="$(side_var "$legacy_side" "TELEOP_PORT" || true)"
          fi
        fi
        [[ -z "$value" ]] && continue
        [[ ! -e "$value" ]] && echo "- ${named_var}(${value}) 장치가 없습니다."
        if [[ -e "$value" ]] && device_is_busy "$value"; then
          echo "- ${named_var}(${value}) 를 다른 프로세스가 점유 중입니다."
        fi
      done
    done < <(arm_sides || true)
  fi
fi

exit "$failures"
