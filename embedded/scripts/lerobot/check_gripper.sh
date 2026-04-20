#!/usr/bin/env bash

set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="$ROOT_DIR/config/lerobot/teleop.env"
DEFAULT_CALIBRATION_ROOT="$ROOT_DIR/calibration/lerobot/shared"

cd "$ROOT_DIR"

usage() {
  cat <<'EOF'
사용법:
  ./scripts/lerobot/check_gripper.sh [--pair <N|all>]

기능:
  - 해당 pair 의 leader / follower 그리퍼 상태를 한번에 진단
  - 모터 EEPROM (Min/Max Position Limit, Homing_Offset, Present_Position)
  - 캘리브레이션 JSON (range_min, range_max, drive_mode, homing_offset)
  - 진단 라벨로 OK / NARROW / LOCKED 출력

예시:
  ./scripts/lerobot/check_gripper.sh --pair 1
  ./scripts/lerobot/check_gripper.sh --pair all
EOF
}

PAIR_ARG="all"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --pair) PAIR_ARG="${2:-all}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "알 수 없는 옵션: $1"; usage; exit 1 ;;
  esac
done

if [[ ! -f "$ENV_FILE" ]]; then
  echo "teleop 설정 파일이 없습니다: $ENV_FILE"; exit 1
fi
# shellcheck disable=SC1090
source "$ENV_FILE"
CALIBRATION_ROOT="${HF_LEROBOT_CALIBRATION:-$DEFAULT_CALIBRATION_ROOT}"

if [[ "$PAIR_ARG" == "all" ]]; then
  if [[ -z "${ARM_COUNT:-}" ]]; then
    echo "ARM_COUNT 미설정. --pair 1 처럼 직접 지정하세요."; exit 1
  fi
  PAIRS=()
  for ((i=1; i<=ARM_COUNT; i++)); do PAIRS+=("$i"); done
else
  IFS=',' read -ra PAIRS <<< "$PAIR_ARG"
fi

run_one() {
  local pair="$1" role="$2"
  local port_var id_var port arm_id json_path subdir
  if [[ "$role" == "follower" ]]; then
    port_var="ARM_${pair}_ROBOT_PORT"
    id_var="ARM_${pair}_ROBOT_ID"
    subdir="robots/so_follower"
  else
    port_var="ARM_${pair}_TELEOP_PORT"
    id_var="ARM_${pair}_TELEOP_ID"
    subdir="teleoperators/so_leader"
  fi
  port="${!port_var:-}"
  arm_id="${!id_var:-}"
  json_path="$CALIBRATION_ROOT/$subdir/${arm_id}.json"

  echo
  echo "┌──────────────────────────────────────────────────────────"
  echo "│  pair ${pair}  /  ${role^^}"
  echo "│    port = ${port:-<unset>}"
  echo "│    id   = ${arm_id:-<unset>}"
  echo "│    json = ${json_path}"
  echo "└──────────────────────────────────────────────────────────"

  if [[ -z "$port" || -z "$arm_id" ]]; then
    echo "  [!] env 설정 누락 — 건너뜁니다."
    return 0
  fi

  uv run python scripts/lerobot/check_gripper.py \
    --port "$port" \
    --json "$json_path" \
    --label "pair${pair}/${role}"
}

for pair in "${PAIRS[@]}"; do
  run_one "$pair" "follower"
  run_one "$pair" "leader"
done
