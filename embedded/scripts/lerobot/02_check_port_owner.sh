#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="$ROOT_DIR/config/lerobot/teleop.env"
failures=0
owner_tool_found=0

echo "[2/5] 포트 점유 상태 확인"
echo

CONFIGURED_PORTS=()

if [[ -f "$ENV_FILE" ]]; then
  # shellcheck disable=SC1090
  source "$ENV_FILE"
  echo "[configured ports]"
  if [[ -n "${ARM_COUNT:-}" ]]; then
    for ((i=1; i<=ARM_COUNT; i++)); do
      robot_var="ARM_${i}_ROBOT_PORT"
      teleop_var="ARM_${i}_TELEOP_PORT"
      echo "${robot_var}=${!robot_var:-<unset>}"
      echo "${teleop_var}=${!teleop_var:-<unset>}"
      CONFIGURED_PORTS+=("${!robot_var:-}" "${!teleop_var:-}")
    done
  else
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
    lsof "$device" || true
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

if [[ -f "$ENV_FILE" ]]; then
  for required_port in "${CONFIGURED_PORTS[@]}"; do
    [[ -z "$required_port" ]] && continue
    if [[ ! -e "$required_port" ]]; then
      failures=$((failures + 1))
    elif device_is_busy "$required_port"; then
      failures=$((failures + 1))
    fi
  done

  if [[ -n "${ARM_COUNT:-}" ]]; then
    for ((i=1; i<=ARM_COUNT; i++)); do
      robot_var="ARM_${i}_ROBOT_PORT"
      teleop_var="ARM_${i}_TELEOP_PORT"
      [[ -z "${!robot_var:-}" ]] && failures=$((failures + 1))
      [[ -z "${!teleop_var:-}" ]] && failures=$((failures + 1))
    done
  else
    [[ -z "${ROBOT_PORT:-}" ]] && failures=$((failures + 1))
    [[ -z "${TELEOP_PORT:-}" ]] && failures=$((failures + 1))
  fi
fi

echo
echo "[판정]"
if [[ "$failures" -eq 0 ]]; then
  echo "OK: 설정된 포트가 존재하고 현재 점유되지 않았습니다."
else
  echo "FAIL: 포트 설정 또는 점유 상태에 문제가 있습니다."
  if [[ -n "${ARM_COUNT:-}" ]]; then
    for ((i=1; i<=ARM_COUNT; i++)); do
      robot_var="ARM_${i}_ROBOT_PORT"
      teleop_var="ARM_${i}_TELEOP_PORT"
      [[ -z "${!robot_var:-}" ]] && echo "- ${robot_var} 가 설정되지 않았습니다."
      [[ -z "${!teleop_var:-}" ]] && echo "- ${teleop_var} 가 설정되지 않았습니다."
      for named_port in "$robot_var" "$teleop_var"; do
        value="${!named_port:-}"
        [[ -z "$value" ]] && continue
        [[ ! -e "$value" ]] && echo "- ${named_port}(${value}) 장치가 없습니다."
        if [[ -e "$value" ]] && device_is_busy "$value"; then
          echo "- ${named_port}(${value}) 를 다른 프로세스가 점유 중입니다."
        fi
      done
    done
  else
    [[ -z "${ROBOT_PORT:-}" ]] && echo "- ROBOT_PORT 가 설정되지 않았습니다."
    [[ -z "${TELEOP_PORT:-}" ]] && echo "- TELEOP_PORT 가 설정되지 않았습니다."
    if [[ -n "${ROBOT_PORT:-}" && ! -e "${ROBOT_PORT:-}" ]]; then
      echo "- ROBOT_PORT(${ROBOT_PORT}) 장치가 없습니다."
    fi
    if [[ -n "${TELEOP_PORT:-}" && ! -e "${TELEOP_PORT:-}" ]]; then
      echo "- TELEOP_PORT(${TELEOP_PORT}) 장치가 없습니다."
    fi
    if [[ -n "${ROBOT_PORT:-}" && -e "${ROBOT_PORT:-}" ]] && device_is_busy "${ROBOT_PORT:-}"; then
      echo "- ROBOT_PORT(${ROBOT_PORT}) 를 다른 프로세스가 점유 중입니다."
    fi
    if [[ -n "${TELEOP_PORT:-}" && -e "${TELEOP_PORT:-}" ]] && device_is_busy "${TELEOP_PORT:-}"; then
      echo "- TELEOP_PORT(${TELEOP_PORT}) 를 다른 프로세스가 점유 중입니다."
    fi
  fi
fi

exit "$failures"
