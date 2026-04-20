#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="$ROOT_DIR/config/lerobot/teleop.env"
cd "$ROOT_DIR"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "teleop 설정 파일이 없습니다: $ENV_FILE"
  exit 1
fi

if ! command -v uv >/dev/null 2>&1; then
  echo "uv command not found."
  exit 1
fi

# shellcheck disable=SC1090
source "$ENV_FILE"

declare -a PORTS=()

add_port() {
  local port="$1"
  [[ -z "$port" ]] && return 0
  for existing in "${PORTS[@]:-}"; do
    [[ "$existing" == "$port" ]] && return 0
  done
  PORTS+=("$port")
}

if [[ -n "${ARM_COUNT:-}" ]]; then
  for ((i=1; i<=ARM_COUNT; i++)); do
    robot_var="ARM_${i}_ROBOT_PORT"
    teleop_var="ARM_${i}_TELEOP_PORT"
    add_port "${!robot_var:-}"
    add_port "${!teleop_var:-}"
  done
else
  add_port "${ROBOT_PORT:-}"
  add_port "${TELEOP_PORT:-}"
fi

if [[ "${#PORTS[@]}" -eq 0 ]]; then
  echo "해제할 포트가 없습니다."
  exit 1
fi

echo "[info] 아래 포트에서 전체 모터 토크를 끕니다:"
for port in "${PORTS[@]}"; do
  echo "- $port"
done
echo

for port in "${PORTS[@]}"; do
  echo "[release] $port"
  uv run python scripts/lerobot/check_encoder_raw.py --port "$port" --disable-torque
  echo
done

echo "[done] 설정된 모든 arm 포트의 토크 해제를 시도했습니다."
