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
# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/lib/common_env.sh"

declare -a PORTS=()

add_port() {
  local port="$1"
  [[ -z "$port" ]] && return 0
  for existing in "${PORTS[@]:-}"; do
    [[ "$existing" == "$port" ]] && return 0
  done
  PORTS+=("$port")
}

while IFS= read -r side; do
  add_port "$(side_var "$side" "ROBOT_PORT" || true)"
  add_port "$(side_var "$side" "TELEOP_PORT" || true)"
done < <(arm_sides || true)

if [[ "${#PORTS[@]}" -eq 0 ]]; then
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
  uv run python scripts/lerobot/diagnostics/check_encoder_raw.py --port "$port" --disable-torque
  echo
done

echo "[done] 설정된 모든 arm 포트의 토크 해제를 시도했습니다."
