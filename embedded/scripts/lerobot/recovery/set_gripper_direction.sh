#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
ENV_FILE="$ROOT_DIR/config/lerobot/teleop.env"
DEFAULT_CALIBRATION_ROOT="$ROOT_DIR/calibration/lerobot/shared"

SIDE=""
ROLE=""
MODE=""

usage() {
  cat <<'EOF'
사용법:
  ./scripts/lerobot/recovery/set_gripper_direction.sh --side <left|right> --role <leader|follower|both> --mode <normal|invert>

예시:
  ./scripts/lerobot/recovery/set_gripper_direction.sh --side right --role follower --mode invert
  ./scripts/lerobot/recovery/set_gripper_direction.sh --side right --role both --mode normal
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --side)
      SIDE="${2:-}"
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

if [[ -z "$SIDE" || -z "$ROLE" || -z "$MODE" ]]; then
  usage
  exit 1
fi

if [[ ! -f "$ENV_FILE" ]]; then
  echo "teleop 설정 파일이 없습니다: $ENV_FILE"
  exit 1
fi

# shellcheck disable=SC1090
source "$ENV_FILE"
# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/lib/common_env.sh"
CALIBRATION_ROOT="${HF_LEROBOT_CALIBRATION:-$DEFAULT_CALIBRATION_ROOT}"

if ! SIDE="$(normalize_side_strict "$SIDE")"; then
  echo "--side 는 left|right 중 하나여야 합니다."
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

ROBOT_ID="$(side_var "$SIDE" "ROBOT_ID" || true)"
TELEOP_ID="$(side_var "$SIDE" "TELEOP_ID" || true)"

files=()
if [[ "$ROLE" == "follower" || "$ROLE" == "both" ]]; then
  [[ -n "$ROBOT_ID" ]] || { echo "ARM_${SIDE^^}_ROBOT_ID 가 비어 있습니다."; exit 1; }
  files+=("$CALIBRATION_ROOT/robots/so_follower/${ROBOT_ID}.json")
fi
if [[ "$ROLE" == "leader" || "$ROLE" == "both" ]]; then
  [[ -n "$TELEOP_ID" ]] || { echo "ARM_${SIDE^^}_TELEOP_ID 가 비어 있습니다."; exit 1; }
  files+=("$CALIBRATION_ROOT/teleoperators/so_leader/${TELEOP_ID}.json")
fi

cmd=(uv run python scripts/lerobot/recovery/set_gripper_drive_mode.py --mode "$MODE_NUM")
for f in "${files[@]}"; do
  cmd+=(--file "$f")
done

printf '[run]'
printf ' %q' "${cmd[@]}"
printf '\n'
exec "${cmd[@]}"
