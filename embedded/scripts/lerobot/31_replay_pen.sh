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

DATASET_REPO_ID_OVERRIDE="${DATASET_REPO_ID:-}"
DATASET_ROOT_OVERRIDE="${DATASET_ROOT:-}"

# shellcheck disable=SC1090
source "$TELEOP_ENV"
# shellcheck disable=SC1090
source "$RECORD_ENV"
[[ -n "$DATASET_REPO_ID_OVERRIDE" ]] && DATASET_REPO_ID="$DATASET_REPO_ID_OVERRIDE"
[[ -n "$DATASET_ROOT_OVERRIDE" ]] && DATASET_ROOT="$DATASET_ROOT_OVERRIDE"
# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/lib/common_env.sh"
# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/lib/dataset_env.sh"

load_last_dataset_if_needed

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

INSPECT_CMD=(
  uv
  run
  python
  scripts/lerobot/diagnostics/inspect_dataset.py
  "--repo-id=${DATASET_REPO_ID}"
)

if [[ -n "${DATASET_ROOT:-}" ]]; then
  INSPECT_CMD+=("--root=${DATASET_ROOT}")
fi

if [[ -n "${EXPECTED_CAMERA_KEYS:-}" ]]; then
  INSPECT_CMD+=("--expected-camera-keys=${EXPECTED_CAMERA_KEYS}")
fi

echo "[preflight] replay 대상 dataset을 먼저 검사합니다."
printf 'Running:'
printf ' %q' "${INSPECT_CMD[@]}"
printf '\n'
"${INSPECT_CMD[@]}"
echo

if [[ "${REPLAY_ASSUME_YES:-false}" != "true" ]]; then
  echo "[danger] replay는 실제 follower arm을 dataset action대로 움직입니다."
  echo "[danger] record한 side/calibration/dataset이 맞는지 확인하세요."
  read -r -p "계속하려면 REPLAY 를 입력하세요: " confirm
  if [[ "$confirm" != "REPLAY" ]]; then
    echo "[abort] replay를 취소했습니다."
    exit 130
  fi
fi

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
