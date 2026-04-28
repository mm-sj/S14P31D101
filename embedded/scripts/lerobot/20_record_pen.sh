#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TELEOP_ENV="$ROOT_DIR/config/lerobot/teleop.env"
RECORD_ENV="$ROOT_DIR/config/lerobot/record.env"
LEADER_REST_POSE="$ROOT_DIR/config/lerobot/leader_rest_pose.json"
FOLLOWER_REST_POSE="$ROOT_DIR/config/lerobot/follower_rest_pose.json"
DEFAULT_CALIBRATION_DIR="$ROOT_DIR/calibration/lerobot/shared"
SELECTED_SIDE=""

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

COMMAND_OVERRIDE_NAMES=(
  DATASET_REPO_ID
  DATASET_ROOT
  DATASET_PREFIX
  SINGLE_TASK
  NUM_EPISODES
  FPS
  EPISODE_TIME_S
  RESET_TIME_S
  PUSH_TO_HUB
  AUTO_REST_MOVES
  REST_MAX_START_DELTA_DEG
  REST_MAX_FOLLOWING_ERROR_DEG
  MANAGE_ZMQ_RELAYS
  ZMQ_WAIT_TIMEOUT_S
)
declare -A COMMAND_OVERRIDES=()
for name in "${COMMAND_OVERRIDE_NAMES[@]}"; do
  if [[ -v "$name" ]]; then
    COMMAND_OVERRIDES["$name"]="${!name}"
  fi
done

# shellcheck disable=SC1090
set -a
source "$TELEOP_ENV"
# shellcheck disable=SC1090
source "$RECORD_ENV"
set +a
for name in "${COMMAND_OVERRIDE_NAMES[@]}"; do
  if [[ -v "COMMAND_OVERRIDES[$name]" ]]; then
    export "$name=${COMMAND_OVERRIDES[$name]}"
  fi
done
# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/lib/common_env.sh"
# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/lib/dataset_env.sh"

if [[ "${RECORD_SMOKE:-false}" == "true" ]]; then
  NUM_EPISODES="${SMOKE_NUM_EPISODES:-1}"
  EPISODE_TIME_S="${SMOKE_EPISODE_TIME_S:-30}"
  RESET_TIME_S="${SMOKE_RESET_TIME_S:-5}"
  PUSH_TO_HUB=false
  echo "[smoke] NUM_EPISODES=${NUM_EPISODES} EPISODE_TIME_S=${EPISODE_TIME_S} RESET_TIME_S=${RESET_TIME_S}"
fi

SELECTED_SIDE="$(resolve_selected_side "${ARM_SIDE:-}" || true)"
if [[ -n "${ARM_SIDES:-}" && -z "$SELECTED_SIDE" ]]; then
  echo "record는 한 번에 한 side만 실행합니다. ARM_SIDE=left 또는 ARM_SIDE=right 로 지정하세요."
  exit 2
fi
if [[ -n "$SELECTED_SIDE" ]]; then
  export_side_runtime_env "$SELECTED_SIDE"
  LEADER_REST_POSE="$ROOT_DIR/config/lerobot/leader_${SELECTED_SIDE}_rest_pose.json"
  FOLLOWER_REST_POSE="$ROOT_DIR/config/lerobot/follower_${SELECTED_SIDE}_rest_pose.json"
fi

if [[ "${RESUME:-false}" == "true" && -z "${DATASET_REPO_ID:-}" ]]; then
  load_last_dataset_if_needed
else
  generate_dataset_repo_id_if_needed
fi

if [[ ! -f "$LEADER_REST_POSE" ]]; then
  echo "leader rest pose json 이 없습니다: $LEADER_REST_POSE"
  echo "먼저 ./scripts/lerobot/13_capture_rest_pose.sh ${SELECTED_SIDE:+--side $SELECTED_SIDE }leader 로 rest 자세를 캡처하세요."
  exit 1
fi

if [[ ! -f "$FOLLOWER_REST_POSE" ]]; then
  echo "follower rest pose json 이 없습니다: $FOLLOWER_REST_POSE"
  echo "먼저 ./scripts/lerobot/13_capture_rest_pose.sh ${SELECTED_SIDE:+--side $SELECTED_SIDE }follower 로 rest 자세를 캡처하세요."
  exit 1
fi

export HF_LEROBOT_CALIBRATION="${HF_LEROBOT_CALIBRATION:-$DEFAULT_CALIBRATION_DIR}"
REALSENSE_ZMQ_PORT="${REALSENSE_ZMQ_PORT:-5555}"
REALSENSE_ZMQ_CAMERA_NAME="${REALSENSE_ZMQ_CAMERA_NAME:-front}"
SIDE_ZMQ_PORT="${SIDE_ZMQ_PORT:-5556}"
SIDE_ZMQ_CAMERA_NAME="${SIDE_ZMQ_CAMERA_NAME:-side}"
ZMQ_WAIT_TIMEOUT_S="${ZMQ_WAIT_TIMEOUT_S:-8}"
MANAGE_ZMQ_RELAYS="${MANAGE_ZMQ_RELAYS:-true}"
AUTO_REST_MOVES="${AUTO_REST_MOVES:-true}"
RELAY_PIDS=()
RELAY_LOG_DIR=""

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

DATASET_DIR="$(resolve_dataset_dir)"
if [[ -d "$DATASET_DIR" && "${RESUME:-false}" != "true" && "${RECORD_CLEAN:-false}" != "true" ]]; then
  echo "[error] dataset 경로가 이미 있습니다: $DATASET_DIR"
  echo
  echo "이 상태에서 record를 시작하면 예전 episode와 새 episode를 혼동할 수 있습니다."
  echo "의도를 명확히 해서 다시 실행하세요."
  echo
  echo "  새 이름으로 시작:"
  echo "    DATASET_REPO_ID=team_em/<new_dataset_name> ${SELECTED_SIDE:+ARM_SIDE=$SELECTED_SIDE }./scripts/lerobot/20_record_pen.sh"
  echo
  echo "  기존 dataset에 이어붙이기:"
  echo "    RESUME=true ${SELECTED_SIDE:+ARM_SIDE=$SELECTED_SIDE }./scripts/lerobot/20_record_pen.sh"
  echo
  echo "  기존 dataset을 삭제하고 같은 이름으로 다시 시작:"
  echo "    RECORD_CLEAN=true ${SELECTED_SIDE:+ARM_SIDE=$SELECTED_SIDE }./scripts/lerobot/20_record_pen.sh"
  exit 3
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
  uv run python scripts/lerobot/calibration/internal/goto_rest.py \
    --mode="$mode" \
    --leader-rest-pose "$LEADER_REST_POSE" \
    --follower-rest-pose "$FOLLOWER_REST_POSE"
}

wait_for_zmq_stream() {
  local port="$1"
  local camera_name="$2"
  uv run python scripts/lerobot/diagnostics/wait_for_zmq_stream.py \
    --server-address "127.0.0.1" \
    --port "$port" \
    --camera-name "$camera_name" \
    --timeout-s "$ZMQ_WAIT_TIMEOUT_S"
}

cleanup_zmq_relays() {
  for pid in "${RELAY_PIDS[@]:-}"; do
    if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
      kill "$pid" 2>/dev/null || true
      wait "$pid" 2>/dev/null || true
    fi
  done
  RELAY_PIDS=()
  if [[ -n "$RELAY_LOG_DIR" ]] && [[ -d "$RELAY_LOG_DIR" ]]; then
    rm -rf "$RELAY_LOG_DIR"
  fi
  RELAY_LOG_DIR=""
}

ensure_zmq_stream() {
  local camera_key="$1"
  local port="$2"
  local camera_name="$3"
  local relay_pid relay_log

  if wait_for_zmq_stream "$port" "$camera_name"; then
    return 0
  fi

  if [[ "$MANAGE_ZMQ_RELAYS" != "true" ]]; then
    echo "[error] ${camera_key} relay가 실행 중이 아닙니다."
    echo "        relay 자동 시작을 쓰려면 MANAGE_ZMQ_RELAYS=true 로 실행하세요."
    return 1
  fi

  echo "[info] ${camera_key} relay를 자동 시작합니다..."
  RELAY_LOG_DIR="${RELAY_LOG_DIR:-$(mktemp -d)}"
  relay_log="$RELAY_LOG_DIR/${camera_key}.relay.log"
  "$ROOT_DIR/scripts/lerobot/relay/run_zmq_relay.sh" "$camera_key" >"$relay_log" 2>&1 &
  relay_pid=$!
  RELAY_PIDS+=("$relay_pid")

  sleep 2
  if ! kill -0 "$relay_pid" 2>/dev/null; then
    echo "[error] ${camera_key} relay가 바로 종료되었습니다."
    echo "[relay log: ${camera_key}]"
    sed -n '1,120p' "$relay_log" || true
    return 1
  fi

  if wait_for_zmq_stream "$port" "$camera_name"; then
    return 0
  fi

  echo "[error] ${camera_key} relay는 실행 중이지만 첫 프레임을 보내지 못했습니다."
  echo "[relay log: ${camera_key}]"
  sed -n '1,120p' "$relay_log" || true
  return 1
}

wait_for_robot_cameras() {
  if [[ "${ROBOT_CAMERAS:-}" != *"type: zmq"* ]]; then
    return
  fi

  if [[ -n "$SELECTED_SIDE" ]]; then
    echo "[info] ${SELECTED_SIDE} side ZMQ 카메라 스트림 준비 대기 중..."
  else
    echo "[info] ZMQ 카메라 스트림 준비 대기 중..."
  fi
  while IFS= read -r camera_key; do
    [[ -n "$camera_key" ]] || continue
    camera_name="$(zmq_var "$camera_key" "CAMERA_NAME" || true)"
    port="$(zmq_var "$camera_key" "PORT" || true)"
    if [[ -n "$camera_name" ]] && [[ -n "$port" ]] && [[ "${ROBOT_CAMERAS:-}" == *"camera_name: \"${camera_name}\""* ]]; then
      ensure_zmq_stream "$camera_key" "$port" "$camera_name"
    fi
  done < <(zmq_camera_keys)
}

: "${EPISODE_REMINDER_INTERVAL_S:=5}"
: "${EPISODE_WARN_AFTER_S:=20}"

CMD_PID=""
TIMER_PID=""
LOG_DIR=""
LOG_PIPE=""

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
stop_timer() {
  if [[ -n "$TIMER_PID" ]] && kill -0 "$TIMER_PID" 2>/dev/null; then
    kill "$TIMER_PID" 2>/dev/null || true
    wait "$TIMER_PID" 2>/dev/null || true
  fi
  TIMER_PID=""
}

cleanup_logs() {
  if [[ -n "$LOG_DIR" ]] && [[ -d "$LOG_DIR" ]]; then
    rm -rf "$LOG_DIR"
  fi
  LOG_DIR=""
  LOG_PIPE=""
}

abort_now() {
  echo
  echo "[abort] Ctrl+C 감지. 현재 episode 는 저장하지 않고 즉시 종료합니다."
  echo "[abort] 자동 rest 이동은 실행하지 않습니다. 필요하면 나중에 수동으로 14_rest_test.sh 를 실행하세요."
  FINAL_PARK_DONE=true
  stop_timer
  if [[ -n "$CMD_PID" ]] && kill -0 "$CMD_PID" 2>/dev/null; then
    kill "$CMD_PID" 2>/dev/null || true
    wait "$CMD_PID" 2>/dev/null || true
  fi
  CMD_PID=""
  cleanup_logs
  exit 130
}

FINAL_PARK_ARMED=false
final_park() {
  if [[ "$FINAL_PARK_ARMED" != "true" ]]; then
    return
  fi
  if [[ "$FINAL_PARK_DONE" == "true" ]]; then
    return
  fi
  FINAL_PARK_DONE=true
  echo
  echo "=== Final park ==="
  goto_rest park || echo "[warn] final park 실패 (무시하고 종료)"
}
on_exit() {
  final_park
  cleanup_zmq_relays
}
trap on_exit EXIT
trap abort_now INT TERM

BASE_CMD=(
  uv
  run
  python
  scripts/lerobot/runtime/record_with_safety.py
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
echo "=== Camera preflight ==="
wait_for_robot_cameras

echo
echo "=== Initial prep (wiggle + goto rest) ==="
if [[ -n "$SELECTED_SIDE" ]]; then
  echo "[info] selected side: $SELECTED_SIDE"
fi
if [[ "$AUTO_REST_MOVES" == "true" ]]; then
  goto_rest prep
  FINAL_PARK_ARMED=true
  echo "[prep] 초기 rest 이동 완료. 이제 바로 첫 episode 를 시작할 수 있습니다."
else
  echo "[safe] AUTO_REST_MOVES=false 이므로 초기 prep 이동을 건너뜁니다."
  echo "[safe] 필요한 경우 record 전에 직접 실행하세요:"
  echo "       ./scripts/lerobot/14_rest_test.sh ${SELECTED_SIDE:+--side $SELECTED_SIDE }prep"
fi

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
  if [[ "$AUTO_REST_MOVES" == "true" ]]; then
    echo "[info] prep 완료. 지금부터 카메라 warmup + lerobot-record 초기화가 진행됩니다."
  else
    echo "[info] 자동 prep 없이 카메라 warmup + lerobot-record 초기화가 진행됩니다."
  fi
  echo "[info] 실제 기록 시작 시점은 아래에 '=== 실제 기록 시작 ===' 배너가 뜨는 순간입니다."
  CMD=("${BASE_CMD[@]}" "$RESUME_FLAG")
  printf 'Running:'
  printf ' %q' "${CMD[@]}"
  printf '\n'
  set +e
  LOG_DIR="$(mktemp -d)"
  LOG_PIPE="$LOG_DIR/record.pipe"
  mkfifo "$LOG_PIPE"
  "${CMD[@]}" >"$LOG_PIPE" 2>&1 &
  CMD_PID=$!
  TIMER_PID=""
  while IFS= read -r line; do
    printf '%s\n' "$line"
    if [[ "$line" == *"Recording episode "* ]]; then
      echo
      echo "==================================="
      echo "=== 실제 기록 시작 ==="
      echo "==================================="
      echo
      if [[ -z "$TIMER_PID" ]]; then
        episode_timer &
        TIMER_PID=$!
      fi
    fi
  done <"$LOG_PIPE"
  wait "$CMD_PID"
  cmd_status=$?
  CMD_PID=""
  stop_timer
  cleanup_logs
  set -e
  if [[ $cmd_status -ne 0 ]]; then
    echo "[warn] lerobot-record 종료 코드 != 0, 루프 중단"
    break
  fi

  if [[ $i -lt $NUM_EPISODES && "$AUTO_REST_MOVES" == "true" ]]; then
    echo "--- prep (next episode) ---"
    echo "[info] → 로 저장된 episode 이후 rest 자세로 복귀한 뒤 다음 episode 를 시작합니다."
    goto_rest prep
    echo "[prep] 다음 episode 준비 완료"
  elif [[ $i -lt $NUM_EPISODES ]]; then
    echo "[safe] AUTO_REST_MOVES=false 이므로 다음 episode 전 자동 prep 이동을 건너뜁니다."
  fi
done

VERIFY_CMD=(
  uv
  run
  python
  scripts/lerobot/diagnostics/inspect_dataset.py
  "--repo-id=${DATASET_REPO_ID}"
)
if [[ -n "${DATASET_ROOT:-}" ]]; then
  VERIFY_CMD+=("--root=${DATASET_ROOT}")
fi

if "${VERIFY_CMD[@]}" >/dev/null 2>&1; then
  write_last_dataset
else
  echo "[warn] 저장된 episode 를 확인하지 못해 last dataset pointer 를 갱신하지 않았습니다."
fi

if [[ "$AUTO_REST_MOVES" == "true" ]]; then
  echo "[info] AUTO_REST_MOVES=true 이므로 종료 시 final park 가 실행됩니다."
else
  echo "[safe] AUTO_REST_MOVES=false 이므로 종료 시 final park 를 실행하지 않습니다."
fi
