#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="$ROOT_DIR/config/lerobot/teleop.env"
DEFAULT_CALIBRATION_ROOT="$ROOT_DIR/calibration/lerobot/shared"
BACKUP_ROOT="$ROOT_DIR/calibration/lerobot/backups"

PAIR_NUM=""
CAL_MODE=""
FORCE_RECALIBRATE=false

usage() {
  cat <<'EOF'
사용법:
  ./scripts/lerobot/calibrate_pair.sh [--force] --pair <N> (--leader | --follower | --both)

예시:
  ./scripts/lerobot/calibrate_pair.sh --pair 2 --leader
  ./scripts/lerobot/calibrate_pair.sh --force --pair 2 --follower
  ./scripts/lerobot/calibrate_pair.sh --force --pair 2 --both

설명:
  - teleop.env 의 ARM_N_* 설정을 읽어 해당 pair 의 port/id 를 자동으로 사용합니다.
  - --force 는 기존 calibration 파일을 backup 폴더로 이동한 뒤 새 calibration 을 강제로 수행합니다.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --force)
      FORCE_RECALIBRATE=true
      shift
      ;;
    --pair|-p)
      PAIR_NUM="${2:-}"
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

if [[ -z "$PAIR_NUM" || -z "$CAL_MODE" ]]; then
  usage
  exit 1
fi

if [[ ! "$PAIR_NUM" =~ ^[1-9][0-9]*$ ]]; then
  echo "--pair 는 1 이상의 정수여야 합니다."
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

export HF_LEROBOT_CALIBRATION="${HF_LEROBOT_CALIBRATION:-$DEFAULT_CALIBRATION_ROOT}"
CALIBRATION_ROOT="$HF_LEROBOT_CALIBRATION"
mkdir -p "$BACKUP_ROOT"

ROBOT_PORT_VAR="ARM_${PAIR_NUM}_ROBOT_PORT"
ROBOT_ID_VAR="ARM_${PAIR_NUM}_ROBOT_ID"
TELEOP_PORT_VAR="ARM_${PAIR_NUM}_TELEOP_PORT"
TELEOP_ID_VAR="ARM_${PAIR_NUM}_TELEOP_ID"

ROBOT_PORT="${!ROBOT_PORT_VAR:-}"
ROBOT_ID="${!ROBOT_ID_VAR:-}"
TELEOP_PORT="${!TELEOP_PORT_VAR:-}"
TELEOP_ID="${!TELEOP_ID_VAR:-}"

if [[ "$CAL_MODE" == "follower" || "$CAL_MODE" == "both" ]]; then
  [[ -n "$ROBOT_PORT" ]] || { echo "${ROBOT_PORT_VAR} 가 비어 있습니다."; exit 1; }
  [[ -n "$ROBOT_ID" ]] || { echo "${ROBOT_ID_VAR} 가 비어 있습니다."; exit 1; }
fi

if [[ "$CAL_MODE" == "leader" || "$CAL_MODE" == "both" ]]; then
  [[ -n "$TELEOP_PORT" ]] || { echo "${TELEOP_PORT_VAR} 가 비어 있습니다."; exit 1; }
  [[ -n "$TELEOP_ID" ]] || { echo "${TELEOP_ID_VAR} 가 비어 있습니다."; exit 1; }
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
    echo "│  ▶ 캘리브레이션 대상: pair ${PAIR_NUM}  /  FOLLOWER (로봇팔)"
  else
    echo "│  ▶ 캘리브레이션 대상: pair ${PAIR_NUM}  /  LEADER (조작팔)"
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

  uv run python scripts/lerobot/calibrate_arm.py \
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

