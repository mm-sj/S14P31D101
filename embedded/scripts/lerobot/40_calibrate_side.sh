#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="$ROOT_DIR/config/lerobot/teleop.env"
DEFAULT_CALIBRATION_ROOT="$ROOT_DIR/calibration/lerobot/shared"
BACKUP_ROOT="$ROOT_DIR/calibration/lerobot/backups"

SIDE=""
CAL_MODE=""
FORCE_RECALIBRATE=false

usage() {
  cat <<'EOF'
사용법:
  ./scripts/lerobot/40_calibrate_side.sh [--force] --side <left|right> (--leader | --follower | --both)

예시:
  ./scripts/lerobot/40_calibrate_side.sh --side left --leader
  ./scripts/lerobot/40_calibrate_side.sh --force --side right --follower
  ./scripts/lerobot/40_calibrate_side.sh --force --side right --both

설명:
  - teleop.env 의 ARM_LEFT/RIGHT_* 설정을 읽어 해당 side 의 port/id 를 자동으로 사용합니다.
  - --force 는 기존 calibration 파일을 backup 폴더로 이동한 뒤 새 calibration 을 강제로 수행합니다.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --force)
      FORCE_RECALIBRATE=true
      shift
      ;;
    --side)
      SIDE="${2:-}"
      shift 2
      ;;
    --leader)
      CAL_MODE="leader"
      shift
      ;;
    --follower)
      CAL_MODE="follower"
      shift
      ;;
    --both)
      CAL_MODE="both"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "알 수 없는 옵션: $1"
      echo
      usage
      exit 1
      ;;
  esac
done

if [[ -z "$SIDE" || -z "$CAL_MODE" ]]; then
  usage
  exit 1
fi

if [[ ! -f "$ENV_FILE" ]]; then
  echo "teleop 설정 파일이 없습니다: $ENV_FILE"
  exit 1
fi

cd "$ROOT_DIR"

if ! command -v uv >/dev/null 2>&1; then
  echo "uv command not found."
  exit 1
fi

# shellcheck disable=SC1090
source "$ENV_FILE"
# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/lib/common_env.sh"

if ! SIDE="$(normalize_side_strict "$SIDE")"; then
  echo "--side 는 left|right 중 하나여야 합니다."
  exit 1
fi

export HF_LEROBOT_CALIBRATION="${HF_LEROBOT_CALIBRATION:-$DEFAULT_CALIBRATION_ROOT}"
CALIBRATION_ROOT="$HF_LEROBOT_CALIBRATION"
mkdir -p "$BACKUP_ROOT"

ROBOT_PORT="$(side_var "$SIDE" "ROBOT_PORT" || true)"
ROBOT_ID="$(side_var "$SIDE" "ROBOT_ID" || true)"
TELEOP_PORT="$(side_var "$SIDE" "TELEOP_PORT" || true)"
TELEOP_ID="$(side_var "$SIDE" "TELEOP_ID" || true)"

if [[ "$CAL_MODE" == "follower" || "$CAL_MODE" == "both" ]]; then
  [[ -n "$ROBOT_PORT" ]] || { echo "ARM_${SIDE^^}_ROBOT_PORT 가 비어 있습니다."; exit 1; }
  [[ -n "$ROBOT_ID" ]] || { echo "ARM_${SIDE^^}_ROBOT_ID 가 비어 있습니다."; exit 1; }
fi

if [[ "$CAL_MODE" == "leader" || "$CAL_MODE" == "both" ]]; then
  [[ -n "$TELEOP_PORT" ]] || { echo "ARM_${SIDE^^}_TELEOP_PORT 가 비어 있습니다."; exit 1; }
  [[ -n "$TELEOP_ID" ]] || { echo "ARM_${SIDE^^}_TELEOP_ID 가 비어 있습니다."; exit 1; }
fi

run_one() {
  local role="$1"
  local port="$2"
  local arm_id="$3"
  local calibration_dir target_fpath backup_fpath ts

  if [[ "$role" == "follower" ]]; then
    calibration_dir="$CALIBRATION_ROOT/robots/so_follower"
  else
    calibration_dir="$CALIBRATION_ROOT/teleoperators/so_leader"
  fi

  mkdir -p "$calibration_dir"
  target_fpath="$calibration_dir/${arm_id}.json"

  echo
  echo "┌─────────────────────────────────────────────────────────────"
  if [[ "$role" == "follower" ]]; then
    echo "│  ▶ 캘리브레이션 대상: ${SIDE} / FOLLOWER (로봇팔)"
  else
    echo "│  ▶ 캘리브레이션 대상: ${SIDE} / LEADER (조작팔)"
  fi
  echo "│     id   = ${arm_id}"
  echo "│     port = ${port}"
  echo "│     file = ${target_fpath}"
  echo "└─────────────────────────────────────────────────────────────"
  echo

  if [[ -f "$target_fpath" ]]; then
    ts="$(date +%Y%m%d_%H%M%S)"
    backup_fpath="$BACKUP_ROOT/${arm_id}.${ts}.json"
    if [[ "$FORCE_RECALIBRATE" == "true" ]]; then
      mv "$target_fpath" "$backup_fpath"
      echo "[backup] 기존 calibration 파일을 백업 위치로 이동했습니다:"
      echo "  $backup_fpath"
      echo "[info] --force 옵션으로 새 calibration 을 강제로 다시 수행합니다."
      echo
    else
      cp "$target_fpath" "$backup_fpath"
      echo "[backup] 기존 calibration 파일을 백업했습니다:"
      echo "  $backup_fpath"
      echo "[info] 이어지는 LeRobot 프롬프트에서 ENTER=기존 파일 사용, c=새 calibration 입니다."
      echo
    fi
  fi

  uv run python scripts/lerobot/calibration/internal/calibrate_arm.py \
    --role "$role" \
    --port "$port" \
    --id "$arm_id" \
    --calibration-dir "$calibration_dir"
}

case "$CAL_MODE" in
  follower)
    run_one follower "$ROBOT_PORT" "$ROBOT_ID"
    ;;
  leader)
    run_one leader "$TELEOP_PORT" "$TELEOP_ID"
    ;;
  both)
    run_one leader "$TELEOP_PORT" "$TELEOP_ID"
    echo
    run_one follower "$ROBOT_PORT" "$ROBOT_ID"
    ;;
esac
