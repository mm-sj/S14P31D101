#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TELEOP_ENV="$ROOT_DIR/config/lerobot/teleop.env"
RECORD_ENV="$ROOT_DIR/config/lerobot/record.env"
LEADER_REST_POSE="$ROOT_DIR/config/lerobot/leader_rest_pose.json"
FOLLOWER_REST_POSE="$ROOT_DIR/config/lerobot/follower_rest_pose.json"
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

if [[ ! -f "$LEADER_REST_POSE" ]]; then
  echo "leader_rest_pose.json 이 없습니다: $LEADER_REST_POSE"
  echo "먼저 ./scripts/lerobot/capture_rest_pose.sh leader 로 rest 자세를 캡처하세요."
  exit 1
fi

if [[ ! -f "$FOLLOWER_REST_POSE" ]]; then
  echo "follower_rest_pose.json 이 없습니다: $FOLLOWER_REST_POSE"
  echo "먼저 ./scripts/lerobot/capture_rest_pose.sh follower 로 rest 자세를 캡처하세요."
  exit 1
fi

# shellcheck disable=SC1090
set -a
source "$TELEOP_ENV"
# shellcheck disable=SC1090
source "$RECORD_ENV"
set +a

export HF_LEROBOT_CALIBRATION="${HF_LEROBOT_CALIBRATION:-$DEFAULT_CALIBRATION_DIR}"

resolve_dataset_dir() {
  if [[ -n "${DATASET_ROOT:-}" ]]; then
    printf '%s\n' "${DATASET_ROOT}"
  else
    local lerobot_home="${HF_LEROBOT_HOME:-${HOME}/.cache/huggingface/lerobot}"
    printf '%s\n' "${lerobot_home}/${DATASET_REPO_ID}"
  fi
}

# 테스트용: RECORD_CLEAN=true 로 실행하면 기존 데이터셋 폴더를 먼저 지움.
# 실제 수집 중에는 절대 켜지 말 것. 누적된 에피소드가 날아갑니다.
if [[ "${RECORD_CLEAN:-false}" == "true" ]]; then
  DATASET_DIR="$(resolve_dataset_dir)"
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

goto_rest() {
  local mode="$1"
  uv run python scripts/lerobot/goto_rest.py \
    --mode="$mode" \
    --leader-rest-pose "$LEADER_REST_POSE" \
    --follower-rest-pose "$FOLLOWER_REST_POSE"
}

: "${EPISODE_REMINDER_INTERVAL_S:=5}"
: "${EPISODE_WARN_AFTER_S:=20}"

episode_timer() {
  local start_ts=$SECONDS
  local next_tick="${EPISODE_REMINDER_INTERVAL_S}"
  local warned=false

  while true; do
    sleep 1
    local elapsed=$((SECONDS - start_ts))

    if (( EPISODE_REMINDER_INTERVAL_S > 0 )) && (( elapsed >= next_tick )); then
      echo "[timer] ${elapsed}s 경과"
      next_tick=$((next_tick + EPISODE_REMINDER_INTERVAL_S))
    fi

    if [[ "$warned" == "false" ]] && (( EPISODE_WARN_AFTER_S > 0 )) && (( elapsed >= EPISODE_WARN_AFTER_S )); then
      echo "[warn] ${elapsed}s 경과. 너무 길어지면 ← 로 이번 episode 폐기 권장"
      warned=true
    fi
  done
}

FINAL_PARK_DONE=false
final_park() {
  if [[ "$FINAL_PARK_DONE" == "true" ]]; then
    return
  fi
  FINAL_PARK_DONE=true
  echo
  echo "=== Final park ==="
  goto_rest park || echo "[warn] final park 실패 (무시하고 종료)"
}
trap final_park EXIT INT TERM

BASE_CMD=(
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
  "--dataset.fps=${FPS}"
  "--dataset.episode_time_s=${EPISODE_TIME_S}"
  "--dataset.reset_time_s=${RESET_TIME_S}"
  "--dataset.push_to_hub=${PUSH_TO_HUB}"
  "--dataset.num_episodes=1"
  "--play_sounds=false"
)

if [[ -n "${ROBOT_CAMERAS:-}" ]]; then
  BASE_CMD+=("--robot.cameras=${ROBOT_CAMERAS}")
fi

if [[ -n "${DATASET_ROOT:-}" ]]; then
  BASE_CMD+=("--dataset.root=${DATASET_ROOT}")
fi

if [[ -n "${DISPLAY_DATA:-}" ]]; then
  BASE_CMD+=("--display_data=${DISPLAY_DATA}")
fi

echo
echo "=== Initial prep (wiggle + goto rest) ==="
goto_rest prep

for ((i=1; i<=NUM_EPISODES; i++)); do
  echo
  echo "==================================="
  echo " Episode ${i} / ${NUM_EPISODES}"
  echo "==================================="

  if [[ $i -gt 1 ]]; then
    RESUME_FLAG="--resume=true"
  else
    RESUME_FLAG="--resume=${RESUME:-false}"
  fi

  echo "--- record ---"
  echo "[info] prep 완료. 지금부터 카메라 warmup + lerobot-record 초기화가 진행됩니다."
  echo "[info] 실제 기록 시작 시점은 아래에 '=== 실제 기록 시작 ===' 배너가 뜨는 순간입니다."
  CMD=("${BASE_CMD[@]}" "$RESUME_FLAG")
  printf 'Running:'
  printf ' %q' "${CMD[@]}"
  printf '\n'
  set +e
  log_dir="$(mktemp -d)"
  log_pipe="$log_dir/record.pipe"
  mkfifo "$log_pipe"
  "${CMD[@]}" >"$log_pipe" 2>&1 &
  cmd_pid=$!
  timer_pid=""
  while IFS= read -r line; do
    printf '%s\n' "$line"
    if [[ "$line" == *"Recording episode "* ]]; then
      echo
      echo "==================================="
      echo "=== 실제 기록 시작 ==="
      echo "==================================="
      echo
      if [[ -z "$timer_pid" ]]; then
        episode_timer &
        timer_pid=$!
      fi
    fi
  done <"$log_pipe"
  wait "$cmd_pid"
  cmd_status=$?
  if [[ -n "$timer_pid" ]] && kill -0 "$timer_pid" 2>/dev/null; then
    kill "$timer_pid" 2>/dev/null || true
    wait "$timer_pid" 2>/dev/null || true
  fi
  rm -rf "$log_dir"
  set -e
  if [[ $cmd_status -ne 0 ]]; then
    echo "[warn] lerobot-record 종료 코드 != 0, 루프 중단"
    break
  fi

  if [[ $i -lt $NUM_EPISODES ]]; then
    echo "--- prep (next episode) ---"
    goto_rest prep
  fi
done

# final park 는 trap (EXIT) 으로 실행됩니다.
