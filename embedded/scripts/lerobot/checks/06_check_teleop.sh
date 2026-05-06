#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
ENV_FILE="$ROOT_DIR/config/lerobot/teleop.env"
cd "$ROOT_DIR"

echo "[6/6] teleop 추종 동작 확인"
echo

if [[ ! -f "$ENV_FILE" ]]; then
  echo "teleop 설정 파일이 없습니다: $ENV_FILE"
  exit 1
fi

# shellcheck disable=SC1090
source "$ENV_FILE"
# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/lib/common_env.sh"

if ! command -v uv >/dev/null 2>&1; then
  echo "uv command not found."
  exit 1
fi

mapfile -t SIDES < <(arm_sides || true)
if [[ "${#SIDES[@]}" -eq 0 ]]; then
  echo "ARM_SIDES 가 설정되어 있지 않습니다. 현재는 ARM_LEFT/RIGHT_* 구조만 지원합니다."
  exit 1
fi

TELEOP_PID=""
TELEOP_CHECK_RELEASE_TORQUE_ON_EXIT="${TELEOP_CHECK_RELEASE_TORQUE_ON_EXIT:-false}"
TORQUE_RELEASE_DONE=false

graceful_stop_pid() {
  local pid="$1"
  [[ -z "$pid" ]] && return 0
  if ! kill -0 "$pid" 2>/dev/null; then
    return 0
  fi

  kill -INT "$pid" 2>/dev/null || true
  for _ in {1..10}; do
    if ! kill -0 "$pid" 2>/dev/null; then
      return 0
    fi
    sleep 0.3
  done

  kill "$pid" 2>/dev/null || true
  for _ in {1..10}; do
    if ! kill -0 "$pid" 2>/dev/null; then
      return 0
    fi
    sleep 0.2
  done

  kill -KILL "$pid" 2>/dev/null || true
}

cleanup() {
  if [[ -n "$TELEOP_PID" ]] && kill -0 "$TELEOP_PID" 2>/dev/null; then
    graceful_stop_pid "$TELEOP_PID"
    wait "$TELEOP_PID" 2>/dev/null || true
  fi
  release_torque_once
}

release_torque_once() {
  if [[ "$TORQUE_RELEASE_DONE" == "true" ]]; then
    return 0
  fi
  TORQUE_RELEASE_DONE=true

  if [[ "$TELEOP_CHECK_RELEASE_TORQUE_ON_EXIT" != "true" ]]; then
    return 0
  fi

  echo
  echo "[info] teleop 확인 종료 후 전체 모터 토크 해제를 한 번만 시도합니다..."
  bash "$ROOT_DIR/scripts/lerobot/90_release_all_torque.sh" || \
    echo "[warn] 자동 토크 해제에 실패했습니다. 수동으로 ./scripts/lerobot/90_release_all_torque.sh 를 실행하세요."
}
trap cleanup EXIT INT TERM

start_side() {
  local side="$1"
  echo "[info] ${side} arm teleop를 시작합니다."
  ARM_SIDE="$side" START_PREVIEW=false DISPLAY_DATA=false TELEOP_AUTO_RELEASE_TORQUE_ON_EXIT=false \
    bash "$ROOT_DIR/scripts/lerobot/10_run_teleop.sh" &
  TELEOP_PID=$!
  sleep 3
  if ! kill -0 "$TELEOP_PID" 2>/dev/null; then
    echo "[error] ${side} arm teleop가 바로 종료되었습니다. 위 로그를 확인하세요."
    return 1
  fi
  return 0
}

stop_side() {
  if [[ -n "$TELEOP_PID" ]] && kill -0 "$TELEOP_PID" 2>/dev/null; then
    graceful_stop_pid "$TELEOP_PID"
    wait "$TELEOP_PID" 2>/dev/null || true
  fi
  TELEOP_PID=""
}

confirm_step() {
  local prompt="$1"
  while true; do
    read -r -p "$prompt [y/n]: " yn
    case "$yn" in
      y|Y) return 0 ;;
      n|N) return 1 ;;
      *) echo "y 또는 n 을 입력하세요." ;;
    esac
  done
}

failures=0

for side in "${SIDES[@]}"; do
  leader_id="$(side_var "$side" "TELEOP_ID" || printf 'leader_%s' "$side")"
  follower_id="$(side_var "$side" "ROBOT_ID" || printf 'follower_%s' "$side")"

  echo
  echo "----------------------------------------"
  echo "${side} 단독 teleop 확인"
  echo "----------------------------------------"
  read -r -p "${leader_id}를 움직여 ${follower_id}가 잘 따라오는지 확인할 준비가 되면 ENTER: "

  if start_side "$side"; then
    echo "[안내] 지금 ${leader_id}를 천천히 움직여 ${follower_id} 추종을 확인하세요."
    if confirm_step "${side} 단독 teleop가 정상적으로 동작합니까?"; then
      echo "[ok] ${side} 단독 teleop 정상"
    else
      echo "[fail] ${side} 단독 teleop 이상"
      failures=$((failures + 1))
    fi
  else
    failures=$((failures + 1))
  fi

  stop_side
done

if [[ "${#SIDES[@]}" -gt 1 ]]; then
  echo
  echo "----------------------------------------"
  echo "전체 side 동시 teleop 확인"
  echo "----------------------------------------"
  read -r -p "여러 side를 동시에 올려 서로 간섭 없이 동작하는지 볼 준비가 되면 ENTER: "

  START_PREVIEW=false DISPLAY_DATA=false TELEOP_AUTO_RELEASE_TORQUE_ON_EXIT=false \
    bash "$ROOT_DIR/scripts/lerobot/10_run_teleop.sh" &
  TELEOP_PID=$!
  sleep 3
  if ! kill -0 "$TELEOP_PID" 2>/dev/null; then
    echo "[error] 전체 teleop가 바로 종료되었습니다. 위 로그를 확인하세요."
    failures=$((failures + 1))
  else
    echo "[안내] 각 leader를 천천히 움직여 대응하는 follower만 따라오는지 확인하세요."
    if confirm_step "전체 side 동시 teleop가 정상적으로 동작합니까?"; then
      echo "[ok] 전체 side 동시 teleop 정상"
    else
      echo "[fail] 전체 side 동시 teleop 이상"
      failures=$((failures + 1))
    fi
  fi
  stop_side
fi

echo
echo "[판정]"
if [[ "$failures" -eq 0 ]]; then
  echo "OK: 단독/동시 teleop 추종 확인이 완료되었습니다."
else
  echo "FAIL: teleop 추종 확인 중 이상이 있었습니다."
fi

exit "$failures"
