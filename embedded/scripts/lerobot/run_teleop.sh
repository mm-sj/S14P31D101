#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="$ROOT_DIR/config/lerobot/teleop.env"
# TODO: remove legacy config/teleop fallback after all active branches migrate.
LEGACY_ENV_FILE="$ROOT_DIR/config/teleop/teleop.env"
DEFAULT_CALIBRATION_DIR="$ROOT_DIR/calibration/lerobot/shared"

cd "$ROOT_DIR"

if ! command -v uv >/dev/null 2>&1; then
  echo "uv command not found."
  echo "먼저 uv를 설치한 뒤 ./scripts/bootstrap.sh 를 실행하세요."
  exit 1
fi

if [[ ! -f "$ENV_FILE" && -f "$LEGACY_ENV_FILE" ]]; then
  echo "[deprecated] legacy teleop 설정을 사용합니다: $LEGACY_ENV_FILE"
  echo "[deprecated] 새 경로는 config/lerobot/teleop.env 입니다."
  ENV_FILE="$LEGACY_ENV_FILE"
fi

if [[ ! -f "$ENV_FILE" ]]; then
  echo "teleop 설정 파일이 없습니다: $ENV_FILE"
  echo "예시 파일을 복사해서 채우세요:"
  echo "  cp config/lerobot/teleop.env.example config/lerobot/teleop.env"
  exit 1
fi

# shellcheck disable=SC1090
source "$ENV_FILE"

export HF_LEROBOT_CALIBRATION="${HF_LEROBOT_CALIBRATION:-$DEFAULT_CALIBRATION_DIR}"

: "${ROBOT_TYPE:?ROBOT_TYPE is required}"
: "${ROBOT_PORT:?ROBOT_PORT is required}"
: "${ROBOT_ID:?ROBOT_ID is required}"
: "${TELEOP_TYPE:?TELEOP_TYPE is required}"
: "${TELEOP_PORT:?TELEOP_PORT is required}"
: "${TELEOP_ID:?TELEOP_ID is required}"

CMD=(
  uv
  run
  lerobot-teleoperate
  "--robot.type=${ROBOT_TYPE}"
  "--robot.port=${ROBOT_PORT}"
  "--robot.id=${ROBOT_ID}"
  "--teleop.type=${TELEOP_TYPE}"
  "--teleop.port=${TELEOP_PORT}"
  "--teleop.id=${TELEOP_ID}"
)

if [[ -n "${ROBOT_CAMERAS:-}" ]]; then
  CMD+=("--robot.cameras=${ROBOT_CAMERAS}")
fi

if [[ -n "${DISPLAY_DATA:-}" ]]; then
  CMD+=("--display_data=${DISPLAY_DATA}")
fi

printf 'Running:'
printf ' %q' "${CMD[@]}"
printf '\n'

"${CMD[@]}"
