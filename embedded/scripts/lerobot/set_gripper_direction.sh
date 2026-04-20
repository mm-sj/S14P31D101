#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="$ROOT_DIR/config/lerobot/teleop.env"
DEFAULT_CALIBRATION_ROOT="$ROOT_DIR/calibration/lerobot/shared"

PAIR_NUM=""
ROLE=""
MODE=""

usage() {
  cat <<'EOF'
사용법:
  ./scripts/lerobot/set_gripper_direction.sh --pair <N> --role <leader|follower|both> --mode <normal|invert>

예시:
  # pair 2 follower 그리퍼만 반전
  ./scripts/lerobot/set_gripper_direction.sh --pair 2 --role follower --mode invert

  # pair 2 leader/follower 둘 다 normal 로 복구
  ./scripts/lerobot/set_gripper_direction.sh --pair 2 --role both --mode normal
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --pair|-p)
      PAIR_NUM="${2:-}"
      shift 2
      ;;
    --role)
      ROLE="${2:-}"
      shift 2
      ;;
    --mode)
      MODE="${2:-}"
      shift 2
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

if [[ -z "$PAIR_NUM" || -z "$ROLE" || -z "$MODE" ]]; then
  usage
  exit 1
fi

if [[ ! "$PAIR_NUM" =~ ^[1-9][0-9]*$ ]]; then
  echo "--pair 는 1 이상의 정수여야 합니다."
  exit 1
fi

case "$ROLE" in
  leader|follower|both) ;;
  *)
    echo "--role 은 leader|follower|both 중 하나여야 합니다."
    exit 1
    ;;
esac

case "$MODE" in
  normal) MODE_NUM=0 ;;
  invert) MODE_NUM=1 ;;
  *)
    echo "--mode 는 normal|invert 중 하나여야 합니다."
    exit 1
    ;;
esac

if [[ ! -f "$ENV_FILE" ]]; then
  echo "teleop 설정 파일이 없습니다: $ENV_FILE"
  exit 1
fi

# shellcheck disable=SC1090
source "$ENV_FILE"
CALIBRATION_ROOT="${HF_LEROBOT_CALIBRATION:-$DEFAULT_CALIBRATION_ROOT}"

ROBOT_ID_VAR="ARM_${PAIR_NUM}_ROBOT_ID"
TELEOP_ID_VAR="ARM_${PAIR_NUM}_TELEOP_ID"
ROBOT_ID="${!ROBOT_ID_VAR:-}"
TELEOP_ID="${!TELEOP_ID_VAR:-}"

files=()
if [[ "$ROLE" == "follower" || "$ROLE" == "both" ]]; then
  [[ -n "$ROBOT_ID" ]] || { echo "${ROBOT_ID_VAR} 가 비어 있습니다."; exit 1; }
  files+=("$CALIBRATION_ROOT/robots/so_follower/${ROBOT_ID}.json")
fi
if [[ "$ROLE" == "leader" || "$ROLE" == "both" ]]; then
  [[ -n "$TELEOP_ID" ]] || { echo "${TELEOP_ID_VAR} 가 비어 있습니다."; exit 1; }
  files+=("$CALIBRATION_ROOT/teleoperators/so_leader/${TELEOP_ID}.json")
fi

cmd=(uv run python scripts/lerobot/set_gripper_drive_mode.py --mode "$MODE_NUM")
for f in "${files[@]}"; do
  cmd+=(--file "$f")
done

printf '[run]'
printf ' %q' "${cmd[@]}"
printf '\n'
exec "${cmd[@]}"
