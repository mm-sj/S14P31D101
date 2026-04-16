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

export HF_LEROBOT_CALIBRATION="${HF_LEROBOT_CALIBRATION:-$DEFAULT_CALIBRATION_DIR}"

# 테스트용: RECORD_CLEAN=true 로 실행하면 기존 데이터셋 폴더를 먼저 지움.
# 실제 수집 중에는 절대 켜지 말 것. 누적된 에피소드가 날아갑니다.
if [[ "${RECORD_CLEAN:-false}" == "true" ]]; then
  DATASET_DIR="${HOME}/.cache/huggingface/lerobot/${DATASET_REPO_ID}"
  if [[ -d "$DATASET_DIR" ]]; then
    echo "[clean] Removing existing dataset: $DATASET_DIR"
    rm -rf "$DATASET_DIR"
  fi
fi

: "${ROBOT_TYPE:?ROBOT_TYPE is required}"
: "${ROBOT_PORT:?ROBOT_PORT is required}"
: "${ROBOT_ID:?ROBOT_ID is required}"
: "${TELEOP_TYPE:?TELEOP_TYPE is required}"
: "${TELEOP_PORT:?TELEOP_PORT is required}"
: "${TELEOP_ID:?TELEOP_ID is required}"
: "${DATASET_REPO_ID:?DATASET_REPO_ID is required}"
: "${SINGLE_TASK:?SINGLE_TASK is required}"
: "${NUM_EPISODES:?NUM_EPISODES is required}"
: "${FPS:?FPS is required}"
: "${EPISODE_TIME_S:?EPISODE_TIME_S is required}"
: "${RESET_TIME_S:?RESET_TIME_S is required}"
: "${PUSH_TO_HUB:?PUSH_TO_HUB is required}"

CMD=(
  uv
  run
  lerobot-record
  "--robot.type=${ROBOT_TYPE}"
  "--robot.port=${ROBOT_PORT}"
  "--robot.id=${ROBOT_ID}"
  "--teleop.type=${TELEOP_TYPE}"
  "--teleop.port=${TELEOP_PORT}"
  "--teleop.id=${TELEOP_ID}"
  "--dataset.repo_id=${DATASET_REPO_ID}"
  "--dataset.single_task=${SINGLE_TASK}"
  "--dataset.num_episodes=${NUM_EPISODES}"
  "--dataset.fps=${FPS}"
  "--dataset.episode_time_s=${EPISODE_TIME_S}"
  "--dataset.reset_time_s=${RESET_TIME_S}"
  "--dataset.push_to_hub=${PUSH_TO_HUB}"
  "--resume=${RESUME:-false}"
  "--play_sounds=false"
)

if [[ -n "${ROBOT_CAMERAS:-}" ]]; then
  CMD+=("--robot.cameras=${ROBOT_CAMERAS}")
fi

if [[ -n "${DATASET_ROOT:-}" ]]; then
  CMD+=("--dataset.root=${DATASET_ROOT}")
fi

if [[ -n "${DISPLAY_DATA:-}" ]]; then
  CMD+=("--display_data=${DISPLAY_DATA}")
fi

printf 'Running:'
printf ' %q' "${CMD[@]}"
printf '\n'

"${CMD[@]}"
