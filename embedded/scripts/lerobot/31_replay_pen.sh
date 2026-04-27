#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TELEOP_ENV="$ROOT_DIR/config/lerobot/teleop.env"
RECORD_ENV="$ROOT_DIR/config/lerobot/record.env"
DEFAULT_CALIBRATION_DIR="$ROOT_DIR/calibration/lerobot/shared"

cd "$ROOT_DIR"

if ! command -v uv >/dev/null 2>&1; then
  echo "uv command not found."
  echo "먼저 ./scripts/bootstrap.sh 를 실행하세요."
  exit 1
fi

if [[ ! -f "$TELEOP_ENV" ]]; then
  echo "teleop 설정 파일이 없습니다: $TELEOP_ENV"
  echo "  cp config/lerobot/teleop.env.example config/lerobot/teleop.env"
  exit 1
fi

if [[ ! -f "$RECORD_ENV" ]]; then
  echo "record 설정 파일이 없습니다: $RECORD_ENV"
  echo "  cp config/lerobot/record.env.example config/lerobot/record.env"
  exit 1
fi

# shellcheck disable=SC1090
source "$TELEOP_ENV"
# shellcheck disable=SC1090
source "$RECORD_ENV"
# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/lib/common_env.sh"

SELECTED_SIDE="$(resolve_selected_side "${ARM_SIDE:-}" || true)"
if [[ -n "${ARM_SIDES:-}" && -z "$SELECTED_SIDE" ]]; then
  echo "replay는 한 번에 한 side만 실행합니다. ARM_SIDE=left 또는 ARM_SIDE=right 로 지정하세요."
  exit 2
fi
if [[ -n "$SELECTED_SIDE" ]]; then
  export_side_runtime_env "$SELECTED_SIDE"
fi

export HF_LEROBOT_CALIBRATION="${HF_LEROBOT_CALIBRATION:-$DEFAULT_CALIBRATION_DIR}"

: "${ROBOT_TYPE:?ROBOT_TYPE is required}"
: "${ROBOT_PORT:?ROBOT_PORT is required}"
: "${ROBOT_ID:?ROBOT_ID is required}"
: "${DATASET_REPO_ID:?DATASET_REPO_ID is required}"

EPISODE="${1:-0}"

CMD=(
  uv
  run
  python
  scripts/lerobot/runtime/replay_with_safety.py
  "--robot.type=${ROBOT_TYPE}"
  "--robot.port=${ROBOT_PORT}"
  "--robot.id=${ROBOT_ID}"
  "--dataset.repo_id=${DATASET_REPO_ID}"
  "--dataset.episode=${EPISODE}"
  "--play_sounds=false"
)

if [[ -n "${DATASET_ROOT:-}" ]]; then
  CMD+=("--dataset.root=${DATASET_ROOT}")
fi

printf 'Running:'
printf ' %q' "${CMD[@]}"
printf '\n'
if [[ -n "$SELECTED_SIDE" ]]; then
  echo "[info] selected side: $SELECTED_SIDE"
fi

"${CMD[@]}"
