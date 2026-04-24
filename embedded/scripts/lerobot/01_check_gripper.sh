#!/usr/bin/env bash

set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="$ROOT_DIR/config/lerobot/teleop.env"
DEFAULT_CALIBRATION_ROOT="$ROOT_DIR/calibration/lerobot/shared"

cd "$ROOT_DIR"

usage() {
  cat <<'EOF'
사용법:
  ./scripts/lerobot/01_check_gripper.sh [--side <left|right|all>]

기능:
  - 해당 side 의 leader / follower 그리퍼 상태를 한번에 진단
  - 모터 EEPROM (Min/Max Position Limit, Homing_Offset, Present_Position)
  - 캘리브레이션 JSON (range_min, range_max, drive_mode, homing_offset)
  - 진단 라벨로 OK / NARROW / LOCKED 출력

예시:
  ./scripts/lerobot/01_check_gripper.sh --side left
  ./scripts/lerobot/01_check_gripper.sh --side all
EOF
}

SIDE_ARG="all"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --side) SIDE_ARG="${2:-all}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "알 수 없는 옵션: $1"; usage; exit 1 ;;
  esac
done

if [[ ! -f "$ENV_FILE" ]]; then
  echo "teleop 설정 파일이 없습니다: $ENV_FILE"
  exit 1
fi

# shellcheck disable=SC1090
source "$ENV_FILE"
# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/lib/common_env.sh"
CALIBRATION_ROOT="${HF_LEROBOT_CALIBRATION:-$DEFAULT_CALIBRATION_ROOT}"

SIDES=()
if [[ "$SIDE_ARG" == "all" ]]; then
  mapfile -t SIDES < <(arm_sides || true)
else
  if ! SIDE_ARG="$(normalize_side_strict "$SIDE_ARG")"; then
    echo "--side 는 left|right|all 중 하나여야 합니다."
    exit 1
  fi
  SIDES+=("$SIDE_ARG")
fi

if [[ "${#SIDES[@]}" -eq 0 ]]; then
  echo "teleop.env 에서 사용할 side 를 찾지 못했습니다."
  exit 1
fi

run_one() {
  local side="$1"
  local role="$2"
  local port arm_id json_path subdir
  if [[ "$role" == "follower" ]]; then
    port="$(side_var "$side" "ROBOT_PORT" || true)"
    arm_id="$(side_var "$side" "ROBOT_ID" || true)"
    subdir="robots/so_follower"
  else
    port="$(side_var "$side" "TELEOP_PORT" || true)"
    arm_id="$(side_var "$side" "TELEOP_ID" || true)"
    subdir="teleoperators/so_leader"
  fi
  json_path="$CALIBRATION_ROOT/$subdir/${arm_id}.json"

  echo
  echo "┌──────────────────────────────────────────────────────────"
  echo "│  ${side}  /  ${role^^}"
  echo "│    port = ${port:-<unset>}"
  echo "│    id   = ${arm_id:-<unset>}"
  echo "│    json = ${json_path}"
  echo "└──────────────────────────────────────────────────────────"

  if [[ -z "$port" || -z "$arm_id" ]]; then
    echo "  [!] env 설정 누락 — 건너뜁니다."
    return 0
  fi

  uv run python scripts/lerobot/diagnostics/check_gripper.py \
    --port "$port" \
    --json "$json_path" \
    --label "${side}/${role}"
}

for side in "${SIDES[@]}"; do
  run_one "$side" "follower"
  run_one "$side" "leader"
done
