#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"

TARGET=""
MOTOR=""
DIRECTION=""
MAX_DELTA=""
STEP=""
DWELL_S=""
LOAD_LIMIT=""

usage() {
  cat <<'EOF'
사용법:
  ./scripts/lerobot/91_force_move_motor.sh

  ./scripts/lerobot/91_force_move_motor.sh \
    --target left \
    --motor elbow_flex \
    --direction negative

설명:
  잠긴 모터를 아주 조금씩 움직여 풀어보는 interactive 래퍼입니다.
  내부적으로 scripts/lerobot/recovery/force_move_motor.py 를 호출합니다.

target 별칭:
  left          -> /dev/so101_left
  right         -> /dev/so101_right
  leader_left   -> /dev/so101_leader_left
  leader_right  -> /dev/so101_leader_right
  /dev/...      -> 그대로 사용

안전 기본값:
  --max-delta 120
  --step 10
  --dwell-s 0.7
  --load-limit 20
EOF
}

normalize_target() {
  local raw="${1:-}"
  case "$raw" in
    left|l|LEFT|L) printf '/dev/so101_left' ;;
    right|r|RIGHT|R) printf '/dev/so101_right' ;;
    leader_left|ll|LEADER_LEFT) printf '/dev/so101_leader_left' ;;
    leader_right|lr|LEADER_RIGHT) printf '/dev/so101_leader_right' ;;
    /dev/*) printf '%s' "$raw" ;;
    *) return 1 ;;
  esac
}

prompt_if_empty() {
  local var_name="$1"
  local prompt="$2"
  local default_value="${3:-}"
  local answer=""

  if [[ -n "${!var_name:-}" ]]; then
    return 0
  fi

  if [[ -n "$default_value" ]]; then
    read -r -p "$prompt [$default_value]: " answer
    answer="${answer:-$default_value}"
  else
    read -r -p "$prompt: " answer
  fi

  printf -v "$var_name" '%s' "$answer"
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --target|--port)
      TARGET="${2:-}"
      shift 2
      ;;
    --motor)
      MOTOR="${2:-}"
      shift 2
      ;;
    --direction)
      DIRECTION="${2:-}"
      shift 2
      ;;
    --max-delta)
      MAX_DELTA="${2:-}"
      shift 2
      ;;
    --step)
      STEP="${2:-}"
      shift 2
      ;;
    --dwell-s)
      DWELL_S="${2:-}"
      shift 2
      ;;
    --load-limit)
      LOAD_LIMIT="${2:-}"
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

prompt_if_empty TARGET "대상 arm 또는 port (left/right/leader_left/leader_right 또는 /dev/...)"
prompt_if_empty MOTOR "대상 motor (shoulder_pan / shoulder_lift / elbow_flex / wrist_flex / wrist_roll / gripper)"
prompt_if_empty DIRECTION "방향 (auto / positive / negative)" "auto"
prompt_if_empty MAX_DELTA "최대 raw 변위" "120"
prompt_if_empty STEP "한 번에 움직일 raw step" "10"
prompt_if_empty DWELL_S "step 사이 대기 시간(초)" "0.7"
prompt_if_empty LOAD_LIMIT "허용 load 한계(%)" "20"

if ! PORT="$(normalize_target "$TARGET")"; then
  echo "잘못된 target 입니다: $TARGET"
  echo "left/right/leader_left/leader_right 또는 /dev/... 형식으로 입력하세요."
  exit 1
fi

echo
echo "[run] target=$TARGET -> port=$PORT"
echo "[run] motor=$MOTOR direction=$DIRECTION max_delta=$MAX_DELTA step=$STEP dwell_s=$DWELL_S load_limit=$LOAD_LIMIT"
echo

exec uv run python scripts/lerobot/recovery/force_move_motor.py \
  --port "$PORT" \
  --motor "$MOTOR" \
  --direction "$DIRECTION" \
  --max-delta "$MAX_DELTA" \
  --step "$STEP" \
  --dwell-s "$DWELL_S" \
  --load-limit "$LOAD_LIMIT"
