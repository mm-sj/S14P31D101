#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TELEOP_ENV="$ROOT_DIR/config/lerobot/teleop.env"
DEFAULT_CALIBRATION_DIR="$ROOT_DIR/calibration/lerobot/shared"
REQUESTED_SIDE=""

cd "$ROOT_DIR"

usage() {
  echo "usage: ./scripts/lerobot/13_capture_rest_pose.sh [--side <left|right|both>] [leader|follower]"
}

if ! command -v uv >/dev/null 2>&1; then
  echo "uv command not found. 먼저 ./scripts/bootstrap.sh 를 실행하세요."
  exit 1
fi

if [[ ! -f "$TELEOP_ENV" ]]; then
  echo "teleop 설정 파일이 없습니다: $TELEOP_ENV"
  echo "  cp config/lerobot/teleop.env.example config/lerobot/teleop.env"
  exit 1
fi

# shellcheck disable=SC1090
set -a
source "$TELEOP_ENV"
set +a
# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/lib/common_env.sh"

export HF_LEROBOT_CALIBRATION="${HF_LEROBOT_CALIBRATION:-$DEFAULT_CALIBRATION_DIR}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --side)
      if [[ $# -lt 2 ]]; then
        echo "[error] --side 다음에 값(left|right|both) 이 필요합니다." >&2
        usage
        exit 2
      fi
      REQUESTED_SIDE="$2"
      shift 2
      ;;
    *)
      break
      ;;
  esac
done

ROLE="${1:-leader}"
case "$ROLE" in
  leader|follower) ;;
  *)
    usage
    exit 2
    ;;
esac

# ARM_SIDES 에서 설정된 side 목록 수집 (없으면 빈 배열).
CONFIGURED_SIDES=()
mapfile -t CONFIGURED_SIDES < <(arm_sides 2>/dev/null || true)

# SIDES 배열 결정. 빈 문자열("") 은 legacy generic capture 모드.
SIDES=()
if [[ -z "$REQUESTED_SIDE" ]]; then
  if (( ${#CONFIGURED_SIDES[@]} > 0 )); then
    SIDES=("${CONFIGURED_SIDES[@]}")
  else
    SIDES=("")
  fi
else
  NORMALIZED="$(normalize_camera_arm_side "$REQUESTED_SIDE" 2>/dev/null || true)"
  case "$NORMALIZED" in
    both)
      if (( ${#CONFIGURED_SIDES[@]} == 0 )); then
        echo "[error] --side both 는 ARM_SIDES (left right) 설정이 필요합니다." >&2
        exit 2
      fi
      SIDES=("${CONFIGURED_SIDES[@]}")
      ;;
    left|right)
      SIDES=("$NORMALIZED")
      ;;
    *)
      echo "[error] --side 는 left|right|both 중 하나여야 합니다." >&2
      usage
      exit 2
      ;;
  esac
fi

# 루프 안에서 export_side_runtime_env 가 ARM_*_* 가 비면 기존 env 를 그대로 두는
# 케이스를 막기 위해 진입 직전 env 스냅샷을 잡아두고 매 루프 시작 시 복원.
SAVED_ROBOT_PORT="${ROBOT_PORT:-}"
SAVED_ROBOT_ID="${ROBOT_ID:-}"
SAVED_TELEOP_PORT="${TELEOP_PORT:-}"
SAVED_TELEOP_ID="${TELEOP_ID:-}"

for SIDE in "${SIDES[@]}"; do
  ROBOT_PORT="$SAVED_ROBOT_PORT"
  ROBOT_ID="$SAVED_ROBOT_ID"
  TELEOP_PORT="$SAVED_TELEOP_PORT"
  TELEOP_ID="$SAVED_TELEOP_ID"
  export ROBOT_PORT ROBOT_ID TELEOP_PORT TELEOP_ID

  if [[ -n "$SIDE" ]]; then
    export_side_runtime_env "$SIDE"
    if [[ "$ROLE" == "leader" ]]; then
      OUTPUT_PATH="$ROOT_DIR/config/lerobot/leader_${SIDE}_rest_pose.json"
    else
      OUTPUT_PATH="$ROOT_DIR/config/lerobot/follower_${SIDE}_rest_pose.json"
    fi
  else
    if [[ "$ROLE" == "leader" ]]; then
      OUTPUT_PATH="$ROOT_DIR/config/lerobot/leader_rest_pose.json"
    else
      OUTPUT_PATH="$ROOT_DIR/config/lerobot/follower_rest_pose.json"
    fi
  fi

  if [[ "$ROLE" == "leader" ]]; then
    : "${TELEOP_PORT:?TELEOP_PORT is required}"
    : "${TELEOP_ID:?TELEOP_ID is required}"
    PORT_INFO="$TELEOP_ID @ $TELEOP_PORT"
  else
    : "${ROBOT_PORT:?ROBOT_PORT is required}"
    : "${ROBOT_ID:?ROBOT_ID is required}"
    PORT_INFO="$ROBOT_ID @ $ROBOT_PORT"
  fi

  echo
  echo "==> side=${SIDE:-<single>} role=${ROLE} ${PORT_INFO}"
  echo "    output=${OUTPUT_PATH}"

  uv run python scripts/lerobot/calibration/internal/capture_rest_pose.py \
    --role "$ROLE" \
    --output "$OUTPUT_PATH"
done
