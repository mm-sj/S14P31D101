#!/usr/bin/env bash
# S14P31D101-358 — 양팔 (bimanual) record session entry.
#
# - robot.type=bi_so_follower + bi_so_leader (lerobot v0.4.4)
# - state/action dim = 12, feature key prefix `left_*` / `right_*`
# - Calibration id: lerobot BiSO 가 `<robot.id>_left` / `<robot.id>_right` 로 자동 변환.
#   기존 단일팔 calibration 을 그대로 쓰려면 symlink 필요:
#     calibration/lerobot/shared/robots/so_follower/bimanual_follower_left.json -> left.json
#     calibration/lerobot/shared/robots/so_follower/bimanual_follower_right.json -> right.json
#     calibration/lerobot/shared/teleoperators/so_leader/bimanual_leader_left.json -> leader_left.json
#     calibration/lerobot/shared/teleoperators/so_leader/bimanual_leader_right.json -> leader_right.json
# - Rest pose sequential: receiver(right) → source(left).
# - 단일팔 23/20 흐름과 독립. 23 의 line 259-264 guard 영향 X.
#
# 카메라 구성:
#   left_arm_config.cameras  = { front: RealSense, wrist: wrist_left V4L2 }
#   right_arm_config.cameras = { wrist: wrist_right V4L2 }
#   결과 feature: observation.images.left_front, .left_wrist, .right_wrist

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
RECORD_ENV="${RECORD_ENV:-$ROOT_DIR/config/lerobot/record.env}"
TELEOP_ENV="${TELEOP_ENV:-$ROOT_DIR/config/lerobot/teleop.env}"

cd "$ROOT_DIR"

if [[ ! -f "$RECORD_ENV" ]]; then
  echo "record 설정 파일이 없습니다: $RECORD_ENV"
  echo "  cp config/lerobot/record.env.example config/lerobot/record.env"
  exit 1
fi

# env override 보존 (env > record.env > teleop.env > script default)
DATASET_REPO_ID_OVERRIDE="${DATASET_REPO_ID:-}"
SINGLE_TASK_OVERRIDE="${SINGLE_TASK:-}"
NUM_EPISODES_OVERRIDE="${NUM_EPISODES:-}"
DATASET_ROOT_OVERRIDE="${DATASET_ROOT:-}"
RECORD_SESSION_MODE_OVERRIDE="${RECORD_SESSION_MODE:-}"
RESET_TIME_S_OVERRIDE="${RESET_TIME_S:-}"
FPS_OVERRIDE="${FPS:-}"
EPISODE_TIME_S_OVERRIDE="${EPISODE_TIME_S:-}"
DISPLAY_DATA_OVERRIDE="${DISPLAY_DATA:-}"
RECORD_FRONT_SERIAL_OVERRIDE="${RECORD_FRONT_SERIAL:-}"
MAX_RELATIVE_TARGET_OVERRIDE="${MAX_RELATIVE_TARGET:-}"
RESUME_OVERRIDE="${RESUME:-}"

# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/lib/host_local_env.sh"

set -a
if [[ -f "$TELEOP_ENV" ]]; then
  # shellcheck disable=SC1090
  source "$TELEOP_ENV"
fi
# shellcheck disable=SC1090
source "$RECORD_ENV"
set +a

[[ -n "$DATASET_REPO_ID_OVERRIDE" ]] && DATASET_REPO_ID="$DATASET_REPO_ID_OVERRIDE"
[[ -n "$SINGLE_TASK_OVERRIDE" ]] && SINGLE_TASK="$SINGLE_TASK_OVERRIDE"
[[ -n "$NUM_EPISODES_OVERRIDE" ]] && NUM_EPISODES="$NUM_EPISODES_OVERRIDE"
[[ -n "$DATASET_ROOT_OVERRIDE" ]] && DATASET_ROOT="$DATASET_ROOT_OVERRIDE"
[[ -n "$RECORD_SESSION_MODE_OVERRIDE" ]] && RECORD_SESSION_MODE="$RECORD_SESSION_MODE_OVERRIDE"
[[ -n "$RESET_TIME_S_OVERRIDE" ]] && RESET_TIME_S="$RESET_TIME_S_OVERRIDE"
[[ -n "$FPS_OVERRIDE" ]] && FPS="$FPS_OVERRIDE"
[[ -n "$EPISODE_TIME_S_OVERRIDE" ]] && EPISODE_TIME_S="$EPISODE_TIME_S_OVERRIDE"
[[ -n "$DISPLAY_DATA_OVERRIDE" ]] && DISPLAY_DATA="$DISPLAY_DATA_OVERRIDE"
[[ -n "$RECORD_FRONT_SERIAL_OVERRIDE" ]] && RECORD_FRONT_SERIAL="$RECORD_FRONT_SERIAL_OVERRIDE"
[[ -n "$MAX_RELATIVE_TARGET_OVERRIDE" ]] && MAX_RELATIVE_TARGET="$MAX_RELATIVE_TARGET_OVERRIDE"
[[ -n "$RESUME_OVERRIDE" ]] && RESUME="$RESUME_OVERRIDE"

# 안전 기본값: max_relative_target — 단일팔 32_run_policy.sh 와 동일 (robot.env.example: 10 도).
MAX_RELATIVE_TARGET="${MAX_RELATIVE_TARGET:-10}"

# Bimanual fixed values
ARM_SIDE=both
BIMANUAL_FOLLOWER_ID="${BIMANUAL_FOLLOWER_ID:-bimanual_follower}"
BIMANUAL_LEADER_ID="${BIMANUAL_LEADER_ID:-bimanual_leader}"
CALIBRATION_DIR="${HF_LEROBOT_CALIBRATION:-$ROOT_DIR/calibration/lerobot/shared}"

# prompt_history.sh: ask_text / ask_choice + validator + user-home 캐시 영속화
# 23 단일팔 history 와 분리 (single/bimanual dataset 형식이 달라 섞이면 안 됨).
export PROMPT_HISTORY_FILE="${XDG_CACHE_HOME:-$HOME/.cache}/lerobot_prompt_history_28.env"
# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/lib/prompt_history.sh"
prompt_history_init

# trap: SIGINT/비정상 종료 시 사용자에게 양팔 안전 명령 안내.
# BiSO disconnect 가 left/right sequential 이라 중간 실패 시 한쪽 motor 만 torque off 가능.
# 자동 cleanup 은 위험 → 안내만 출력. 자동 안전 처리는 별도 (record_with_safety wrap 단계).
cleanup_on_exit() {
  local code=$?
  if (( code != 0 )); then
    echo
    echo "[28] 비정상 종료 감지 (exit=$code)." >&2
    echo "[28] 양팔 motor 상태/포트 점유 확인 권장:" >&2
    echo "       ./scripts/lerobot/90_release_all_torque.sh   # 양팔 torque 일괄 해제" >&2
    echo "       ./scripts/lerobot/00_check_hw.sh              # 포트/카메라 enumeration 재검증" >&2
  fi
}

# Ctrl+C 핸들러: 자식 lerobot-record (+ rerun viewer) 까지 죽이고 종료.
# 20_record_pen.sh 의 abort_now 패턴 차용. run_bimanual_record 가 자식을 백그라운드로
# 띄우고 RUN_CMD_PID 에 저장하므로, INT/TERM 수신 시 그 PID 트리를 강제 종료한다.
RUN_CMD_PID=""
RUN_LOG_DIR=""

abort_now() {
  echo
  echo "[abort] Ctrl+C 감지. lerobot-record 자식 프로세스를 종료합니다." >&2
  if [[ -n "$RUN_CMD_PID" ]] && kill -0 "$RUN_CMD_PID" 2>/dev/null; then
    # 자식 + 손자 (rerun viewer 등) 까지 잡기 위해 process group 으로 SIGTERM.
    kill -TERM -"$RUN_CMD_PID" 2>/dev/null || kill -TERM "$RUN_CMD_PID" 2>/dev/null || true
    # 짧게 정리 시간 주고, 그래도 살아있으면 SIGKILL.
    sleep 1
    if kill -0 "$RUN_CMD_PID" 2>/dev/null; then
      kill -KILL -"$RUN_CMD_PID" 2>/dev/null || kill -KILL "$RUN_CMD_PID" 2>/dev/null || true
    fi
    wait "$RUN_CMD_PID" 2>/dev/null || true
  fi
  RUN_CMD_PID=""
  if [[ -n "$RUN_LOG_DIR" && -d "$RUN_LOG_DIR" ]]; then
    rm -rf "$RUN_LOG_DIR"
  fi
  RUN_LOG_DIR=""
  exit 130
}

trap cleanup_on_exit EXIT
trap abort_now INT TERM

# ----------------------------------------------------------------------------
# Helpers (23 카피 — 최소 셋)
# ----------------------------------------------------------------------------

prompt_default() {
  local prompt="$1" default="$2" value
  if [[ -n "$default" ]]; then
    read -r -p "${prompt} [${default}]: " value
    printf '%s\n' "${value:-$default}"
  else
    read -r -p "${prompt}: " value
    printf '%s\n' "$value"
  fi
}

prompt_choice() {
  local prompt="$1" default="$2"
  shift 2
  local choices=("$@") value choice idx
  echo "$prompt" >&2
  idx=1
  for choice in "${choices[@]}"; do
    if [[ "$choice" == "$default" ]]; then
      echo "  ${idx}) ${choice} (default)" >&2
    else
      echo "  ${idx}) ${choice}" >&2
    fi
    idx=$((idx + 1))
  done
  read -r -p "선택 [${default}]: " value
  if [[ -z "$value" ]]; then
    printf '%s\n' "$default"
    return 0
  fi
  for choice in "${choices[@]}"; do
    if [[ "$value" == "$choice" ]]; then
      printf '%s\n' "$choice"
      return 0
    fi
  done
  if [[ "$value" =~ ^[0-9]+$ ]] && (( value >= 1 && value <= ${#choices[@]} )); then
    printf '%s\n' "${choices[$((value - 1))]}"
    return 0
  fi
  echo "[error] 잘못된 선택입니다: $value" >&2
  return 2
}

require_value() {
  local name="$1" value="$2"
  if [[ -z "$value" ]]; then
    echo "[error] ${name} 값이 비어 있습니다."
    exit 2
  fi
}

resolve_dataset_dir() {
  if [[ -n "${DATASET_ROOT:-}" ]]; then
    printf '%s\n' "${DATASET_ROOT}"
  else
    local lerobot_home="${HF_LEROBOT_HOME:-${HOME}/.cache/huggingface/lerobot}"
    printf '%s\n' "${lerobot_home}/${DATASET_REPO_ID}"
  fi
}

safe_filename() {
  printf '%s\n' "$1" | tr '/: ' '___' | tr -cd '[:alnum:]_.-'
}

# ----------------------------------------------------------------------------
# Bimanual preflight — Codex 가 권장한 가드
# ----------------------------------------------------------------------------

check_bimanual_preflight() {
  : "${ARM_LEFT_ROBOT_PORT:?ARM_LEFT_ROBOT_PORT (teleop.env)}"
  : "${ARM_RIGHT_ROBOT_PORT:?ARM_RIGHT_ROBOT_PORT (teleop.env)}"
  : "${ARM_LEFT_TELEOP_PORT:?ARM_LEFT_TELEOP_PORT (teleop.env)}"
  : "${ARM_RIGHT_TELEOP_PORT:?ARM_RIGHT_TELEOP_PORT (teleop.env)}"
  # ID preflight — rest 단계의 ROBOT_ID/TELEOP_ID export 에서 unbound 방지
  : "${ARM_LEFT_ROBOT_ID:?ARM_LEFT_ROBOT_ID (teleop.env)}"
  : "${ARM_RIGHT_ROBOT_ID:?ARM_RIGHT_ROBOT_ID (teleop.env)}"
  : "${ARM_LEFT_TELEOP_ID:?ARM_LEFT_TELEOP_ID (teleop.env)}"
  : "${ARM_RIGHT_TELEOP_ID:?ARM_RIGHT_TELEOP_ID (teleop.env)}"

  # 4 ports unique
  local ports=("$ARM_LEFT_ROBOT_PORT" "$ARM_RIGHT_ROBOT_PORT" "$ARM_LEFT_TELEOP_PORT" "$ARM_RIGHT_TELEOP_PORT")
  local seen=""
  for p in "${ports[@]}"; do
    if [[ "$seen" == *"|$p|"* ]]; then
      echo "[error] 양팔 포트가 중복됐습니다: $p" >&2
      echo "  $ARM_LEFT_ROBOT_PORT  $ARM_RIGHT_ROBOT_PORT  $ARM_LEFT_TELEOP_PORT  $ARM_RIGHT_TELEOP_PORT" >&2
      return 2
    fi
    seen="${seen}|$p|"
    if [[ ! -e "$p" ]]; then
      echo "[error] 포트 device 가 존재하지 않습니다: $p" >&2
      return 2
    fi
  done

  # Calibration 파일 (generated id 기준)
  local cal_sub
  for cal_sub in \
    "robots/so_follower/${BIMANUAL_FOLLOWER_ID}_left.json" \
    "robots/so_follower/${BIMANUAL_FOLLOWER_ID}_right.json" \
    "teleoperators/so_leader/${BIMANUAL_LEADER_ID}_left.json" \
    "teleoperators/so_leader/${BIMANUAL_LEADER_ID}_right.json"
  do
    if [[ ! -e "$CALIBRATION_DIR/$cal_sub" ]]; then
      echo "[error] 양팔 calibration 파일 없음: $CALIBRATION_DIR/$cal_sub" >&2
      echo "  symlink 생성 예시:" >&2
      echo "    cd $CALIBRATION_DIR/robots/so_follower && \\" >&2
      echo "    ln -s left.json ${BIMANUAL_FOLLOWER_ID}_left.json && \\" >&2
      echo "    ln -s right.json ${BIMANUAL_FOLLOWER_ID}_right.json" >&2
      return 2
    fi
  done

  # Wrist 카메라 device 존재
  : "${HOST_WRIST_LEFT_DEVICE:?HOST_WRIST_LEFT_DEVICE (host.local.env)}"
  : "${HOST_WRIST_RIGHT_DEVICE:?HOST_WRIST_RIGHT_DEVICE (host.local.env)}"
  for dev in "$HOST_WRIST_LEFT_DEVICE" "$HOST_WRIST_RIGHT_DEVICE"; do
    if [[ ! -e "$dev" ]]; then
      echo "[error] wrist 카메라 device 가 존재하지 않습니다: $dev" >&2
      echo "  현재 /dev/v4l/by-path/:" >&2
      ls /dev/v4l/by-path/ 2>&1 | sed 's/^/    /' >&2
      return 2
    fi
  done

  return 0
}

# ----------------------------------------------------------------------------
# Rest pose sequential (receiver=right → source=left)
# ----------------------------------------------------------------------------

goto_rest_one_side() {
  local side="$1" mode="$2"
  local leader_pose="$ROOT_DIR/config/lerobot/leader_${side}_rest_pose.json"
  local follower_pose="$ROOT_DIR/config/lerobot/follower_${side}_rest_pose.json"
  if [[ ! -f "$leader_pose" || ! -f "$follower_pose" ]]; then
    echo "[rest][error] $side rest pose 파일 누락:" >&2
    echo "  leader  : $leader_pose" >&2
    echo "  follower: $follower_pose" >&2
    return 2
  fi

  local robot_port robot_id teleop_port teleop_id
  case "$side" in
    left)
      robot_port="$ARM_LEFT_ROBOT_PORT"
      robot_id="$ARM_LEFT_ROBOT_ID"
      teleop_port="$ARM_LEFT_TELEOP_PORT"
      teleop_id="$ARM_LEFT_TELEOP_ID"
      ;;
    right)
      robot_port="$ARM_RIGHT_ROBOT_PORT"
      robot_id="$ARM_RIGHT_ROBOT_ID"
      teleop_port="$ARM_RIGHT_TELEOP_PORT"
      teleop_id="$ARM_RIGHT_TELEOP_ID"
      ;;
    *)
      echo "[rest][error] 알 수 없는 side: $side" >&2
      return 2
      ;;
  esac

  echo "[rest] $side mode=$mode (robot=$robot_id, teleop=$teleop_id)"
  # HF_LEROBOT_CALIBRATION 은 lerobot constants 가 import 시점에 한 번 평가하므로
  # shell 단에서 미리 export 해야 한다. goto_rest.py 의 os.environ.setdefault 는
  # 이미 lerobot import 후라 무용. run_bimanual_record 의 export 는 prep 이후라
  # 여기서 inline 으로 한 번 더 주입.
  HF_LEROBOT_CALIBRATION="$CALIBRATION_DIR" \
  ROBOT_PORT="$robot_port" ROBOT_ID="$robot_id" \
  TELEOP_PORT="$teleop_port" TELEOP_ID="$teleop_id" \
    uv run python scripts/lerobot/calibration/internal/goto_rest.py \
      --mode="$mode" \
      --leader-rest-pose "$leader_pose" \
      --follower-rest-pose "$follower_pose"
}

goto_rest_bimanual() {
  local mode="$1"
  # receiver(right) → source(left)
  goto_rest_one_side right "$mode" || return $?
  goto_rest_one_side left "$mode" || return $?
}

# ----------------------------------------------------------------------------
# Bimanual lerobot-record CLI 빌드 + 호출
# ----------------------------------------------------------------------------

resolve_realsense_serial_28() {
  # common_env.sh 의 resolve_realsense_serial 재사용 — 분기 분리 패턴 그대로.
  # shellcheck disable=SC1091
  source "$ROOT_DIR/scripts/lerobot/lib/common_env.sh"
  resolve_realsense_serial "${RECORD_FRONT_SERIAL:-${HOST_FRONT_SERIAL:-auto}}"
}

build_left_arm_cameras_json() {
  # front (RealSense) + wrist (V4L2 wrist_left)
  local front_serial="$1"
  printf '{ front: {type: intelrealsense, serial_number_or_name: "%s", width: %s, height: %s, fps: %s, warmup_s: %s, use_depth: %s}, wrist: {type: opencv, index_or_path: "%s", width: %s, height: %s, fps: %s, warmup_s: %s, fourcc: "%s", backend: %s} }' \
    "$front_serial" \
    "${RECORD_FRONT_WIDTH:-640}" "${RECORD_FRONT_HEIGHT:-480}" "${RECORD_FRONT_FPS:-30}" "${RECORD_FRONT_WARMUP_S:-3}" "${RECORD_FRONT_USE_DEPTH:-false}" \
    "$HOST_WRIST_LEFT_DEVICE" \
    "${RECORD_WRIST_LEFT_WIDTH:-640}" "${RECORD_WRIST_LEFT_HEIGHT:-480}" "${RECORD_WRIST_LEFT_FPS:-30}" "${RECORD_WRIST_LEFT_WARMUP_S:-1}" "${RECORD_WRIST_LEFT_FOURCC:-MJPG}" "${RECORD_WRIST_LEFT_BACKEND:-200}"
}

build_right_arm_cameras_json() {
  # wrist only (V4L2 wrist_right)
  printf '{ wrist: {type: opencv, index_or_path: "%s", width: %s, height: %s, fps: %s, warmup_s: %s, fourcc: "%s", backend: %s} }' \
    "$HOST_WRIST_RIGHT_DEVICE" \
    "${RECORD_WRIST_RIGHT_WIDTH:-640}" "${RECORD_WRIST_RIGHT_HEIGHT:-480}" "${RECORD_WRIST_RIGHT_FPS:-30}" "${RECORD_WRIST_RIGHT_WARMUP_S:-1}" "${RECORD_WRIST_RIGHT_FOURCC:-MJPG}" "${RECORD_WRIST_RIGHT_BACKEND:-200}"
}

run_bimanual_record() {
  local front_serial
  front_serial="$(resolve_realsense_serial_28)"
  if [[ -z "$front_serial" ]]; then
    echo "[error] RealSense serial 검출 실패 (위 진단 메시지 참조)." >&2
    return 2
  fi
  echo "[record] front serial=$front_serial"

  local left_cameras right_cameras
  left_cameras="$(build_left_arm_cameras_json "$front_serial")"
  right_cameras="$(build_right_arm_cameras_json)"

  local episode_time
  episode_time="${EPISODE_TIME_S:-manual}"
  case "${episode_time,,}" in
    manual|none|infinite|0)
      episode_time="${MANUAL_EPISODE_TIME_S:-86400}"
      echo "[manual] EPISODE_TIME_S=${EPISODE_TIME_S} -> arrow-key 종료 모드 (${episode_time}s guard)"
      ;;
  esac

  echo "[record] lerobot-record 호출 (bimanual)"
  export HF_LEROBOT_CALIBRATION="$CALIBRATION_DIR"
  # RealSense read_latest stale-frame 임계 (record_with_safety.apply_realsense_max_age_patch).
  # bimanual get_observation 직렬 처리로 default 500ms 빠듯하게 초과하는 증상 회피.
  export REALSENSE_MAX_AGE_MS="${REALSENSE_MAX_AGE_MS:-2000}"

  # 누적 episode 표시 — RESUME 시 기존 dataset 의 total_episodes 를 시작 지점으로.
  local existing_episodes=0
  local meta_file="$DATASET_DIR/meta/info.json"
  if [[ "$RESUME" == "true" && -f "$meta_file" ]]; then
    existing_episodes="$(python3 -c "import json; print(json.load(open('$meta_file')).get('total_episodes', 0))" 2>/dev/null || echo 0)"
  fi
  echo "[record] 누적 시작점: ${existing_episodes} episode 저장됨 (이번 세션에서 ${NUM_EPISODES}개 추가 예정)"

  # MAX_RELATIVE_TARGET nested — record 중 target jump 가드 (단일팔 robot.env.example 와 동일 10 도).
  # wrapper(lerobot_record_bimanual.py)가 apply_realsense_max_age_patch 만 박고 lerobot_record.main() 호출.
  # CLI 인자는 lerobot-record 와 동일 — main 이 sys.argv 파싱.
  local cli=(
    uv run python "$ROOT_DIR/scripts/lerobot/runtime/lerobot_record_bimanual.py"
    --robot.type=bi_so_follower
    --robot.id="$BIMANUAL_FOLLOWER_ID"
    --robot.left_arm_config.port="$ARM_LEFT_ROBOT_PORT"
    --robot.right_arm_config.port="$ARM_RIGHT_ROBOT_PORT"
    --robot.left_arm_config.use_degrees=true
    --robot.right_arm_config.use_degrees=true
    --robot.left_arm_config.max_relative_target="$MAX_RELATIVE_TARGET"
    --robot.right_arm_config.max_relative_target="$MAX_RELATIVE_TARGET"
    --robot.left_arm_config.cameras="$left_cameras"
    --robot.right_arm_config.cameras="$right_cameras"
    --teleop.type=bi_so_leader
    --teleop.id="$BIMANUAL_LEADER_ID"
    --teleop.left_arm_config.port="$ARM_LEFT_TELEOP_PORT"
    --teleop.right_arm_config.port="$ARM_RIGHT_TELEOP_PORT"
    --dataset.repo_id="$DATASET_REPO_ID"
    --dataset.single_task="$SINGLE_TASK"
    --dataset.num_episodes="$NUM_EPISODES"
    --dataset.fps="${FPS:-30}"
    --dataset.episode_time_s="$episode_time"
    --dataset.reset_time_s="${RESET_TIME_S:-0}"
    --dataset.push_to_hub=false
    --play_sounds=false
    --display_data="${DISPLAY_DATA:-true}"
    --resume="${RESUME:-false}"
  )
  # DATASET_ROOT 명시 (Codex: 누락 시 prompt/resume 판단과 실제 저장 경로가 갈라짐)
  if [[ -n "${DATASET_ROOT:-}" ]]; then
    cli+=(--dataset.root="$DATASET_ROOT")
  fi

  # Episode 카운터 wrap (20번 패턴 차용) — "Recording episode N" 라인 가로채서
  # session=k/NUM_EPISODES + total=existing+k 표시.
  # RUN_LOG_DIR / RUN_CMD_PID 는 abort_now trap 이 접근하도록 전역 사용.
  # setsid 로 자식을 새 process group 에 띄워 Ctrl+C 시 손자(rerun viewer 등) 까지 일괄 종료.
  RUN_LOG_DIR="$(mktemp -d)"
  local LOG_PIPE="$RUN_LOG_DIR/record.pipe"
  mkfifo "$LOG_PIPE"
  setsid "${cli[@]}" >"$LOG_PIPE" 2>&1 &
  RUN_CMD_PID=$!

  # 카운터는 lerobot 의 `Recording episode N` 라인에서 N 을 직접 파싱해 표시.
  # ← 폐기 시 lerobot 은 dataset.num_episodes 변동 없이 같은 N 으로 재진입하므로
  # 단순 +1 카운트(20번 패턴)는 ← 마다 부풀어 오른다. last_idx 비교로 idempotent.
  local session_n=0 total_n last_idx=-1 idx
  while IFS= read -r line; do
    printf '%s\n' "$line"
    if [[ "$line" =~ Recording\ episode\ ([0-9]+) ]]; then
      idx="${BASH_REMATCH[1]}"
      if [[ "$idx" != "$last_idx" ]]; then
        # idx 는 0-based, lerobot 첫 진입 시 idx == existing_episodes.
        session_n=$((idx - existing_episodes + 1))
        total_n=$((idx + 1))
        last_idx="$idx"
        echo
        echo "==================================="
        echo "=== [session ${session_n}/${NUM_EPISODES}] 저장 시 dataset 누적: ${total_n} ==="
        echo "==================================="
      fi
    elif [[ "$line" == *"Re-record episode"* ]]; then
      echo
      echo "==================================="
      echo "=== ← 폐기 감지 — 같은 episode 다시 시도 (idx=${last_idx}) ==="
      echo "==================================="
    fi
  done <"$LOG_PIPE"

  wait "$RUN_CMD_PID"
  local rc=$?
  RUN_CMD_PID=""
  rm -rf "$RUN_LOG_DIR"
  RUN_LOG_DIR=""
  return $rc
}

# ----------------------------------------------------------------------------
# Session note (간단판 — 23 의 패턴 차용)
# ----------------------------------------------------------------------------

append_session_note() {
  local status="$1"
  local dataset_dir notes_file status_label
  dataset_dir="$(resolve_dataset_dir)"
  if [[ -d "$dataset_dir" ]]; then
    notes_file="$dataset_dir/dataset_notes.md"
  else
    local fallback="$ROOT_DIR/outputs/record_sessions"
    mkdir -p "$fallback"
    notes_file="$fallback/$(safe_filename "$DATASET_REPO_ID").md"
  fi
  if [[ "$status" -eq 0 ]]; then
    status_label="success"
  else
    status_label="failure(exit=${status})"
  fi
  mkdir -p "$(dirname "$notes_file")"
  {
    printf '\n## Bimanual Session: %s\n\n' "${SESSION_NAME:-$(date +%Y%m%d_%H%M%S)}"
    printf -- '- date: %s\n' "$(date -Iseconds)"
    printf -- '- status: %s\n' "$status_label"
    printf -- '- dataset_repo_id: `%s`\n' "$DATASET_REPO_ID"
    printf -- '- task: `%s`\n' "$SINGLE_TASK"
    printf -- '- bimanual_follower_id: `%s` (calibration: %s_{left,right}.json)\n' "$BIMANUAL_FOLLOWER_ID" "$BIMANUAL_FOLLOWER_ID"
    printf -- '- bimanual_leader_id: `%s` (calibration: %s_{left,right}.json)\n' "$BIMANUAL_LEADER_ID" "$BIMANUAL_LEADER_ID"
    printf -- '- requested_episodes: %s\n' "$NUM_EPISODES"
    printf -- '- record_mode: `%s`\n' "${RECORD_SESSION_MODE:-batch}"
    printf -- '- feature_keys: `observation.images.left_front, .left_wrist, .right_wrist | state/action dim=12`\n'
    if [[ -n "${SESSION_NOTES:-}" ]]; then
      printf -- '- notes: %s\n' "$SESSION_NOTES"
    fi
  } >> "$notes_file"
  echo "[session] notes appended: $notes_file"
}

# ----------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------

echo "==================================="
echo " LeRobot bimanual task record"
echo "==================================="
echo
echo "양팔 (bimanual) record session. 단일팔 23 흐름과 별개."
echo "  - state/action dim = 12, feature key prefix left_*/right_*"
echo "  - rest pose sequential: right -> left"
echo "  - dataset namespace: *_bimanual_* 권장 (단일팔 dataset 과 분리)"
echo "record profile: $RECORD_ENV"
echo

# Prompts
DEFAULT_DATASET_REPO_ID="${SESSION_DATASET_REPO_ID:-${DATASET_REPO_ID:-}}"
if [[ -z "$DEFAULT_DATASET_REPO_ID" || "$DEFAULT_DATASET_REPO_ID" != *"_bimanual_"* ]]; then
  DEFAULT_DATASET_REPO_ID="ssafy-d101/phone_handoff_bimanual_o1_$(date +%Y%m%d_%H%M%S)"
fi
DATASET_REPO_ID="$(ask_text DATASET_REPO_ID "dataset repo id" "$DEFAULT_DATASET_REPO_ID" validate_repo_id)"
if [[ "$DATASET_REPO_ID" != *"_bimanual_"* && "$DATASET_REPO_ID" != *"_bimanual"* ]]; then
  echo "[warn] DATASET_REPO_ID 가 '*_bimanual_*' 패턴이 아닙니다 — 단일팔 dataset 과 혼동 위험." >&2
  CONFIRM_NAME="$(ask_choice DATASET_REPO_ID_CONFIRM "이대로 진행할까요?" "no" no yes)"
  [[ "$CONFIRM_NAME" == "yes" ]] || exit 2
fi

DEFAULT_TASK="${SESSION_TASK:-${SINGLE_TASK:-phone_handoff_bimanual}}"
SINGLE_TASK="$(ask_text SINGLE_TASK "task label" "$DEFAULT_TASK")"

NUM_EPISODES="$(ask_choice NUM_EPISODES_CHOICE "episode 수" "${SESSION_NUM_EPISODES:-1}" 1 5 10 15 20 custom)"
if [[ "$NUM_EPISODES" == "custom" ]]; then
  NUM_EPISODES="$(ask_text NUM_EPISODES_CUSTOM "custom episodes" "1" validate_positive_int)"
fi

RECORD_SESSION_MODE="$(ask_choice RECORD_SESSION_MODE "record mode" "${RECORD_SESSION_MODE:-batch}" batch loop)"

DEFAULT_RESET="${RESET_TIME_S:-0}"
RESET_TIME_S="$(ask_text RESET_TIME_S "episode 사이 정비 시간(s, 정수 0~10)" "$DEFAULT_RESET" validate_int_range_0_10)"

DATASET_DIR="$(resolve_dataset_dir)"
DATASET_META="$DATASET_DIR/meta/info.json"

# 가드 1: dataset 디렉토리는 있지만 meta/info.json 이 없음 = 이전 record 실패 흔적.
# RESUME=true 면 lerobot 이 Hub fallback 으로 가 404, RESUME=false 면 dataset 생성에서 실패.
# rest 전에 abort 해서 모터를 불필요하게 움직이지 않게 한다.
if [[ -d "$DATASET_DIR" && ! -f "$DATASET_META" ]]; then
  echo "[error] dataset 디렉토리는 존재하지만 meta/info.json 이 없습니다: $DATASET_DIR" >&2
  echo "        이전 record 시도가 setup 단계에서 실패하면서 빈 디렉토리만 남긴 흔적입니다." >&2
  echo "        RESUME=true 로 가도 lerobot-record 가 Hub 로 가서 404 로 죽고," >&2
  echo "        RESUME=false 로 가도 dataset 생성 단계에서 실패합니다. 아래 중 선택:" >&2
  echo "        1) 빈 디렉토리 격리 →" >&2
  echo "             mv \"$DATASET_DIR\" \"${DATASET_DIR}.empty-\$(date +%Y%m%d-%H%M%S)\"" >&2
  echo "        2) 빈 디렉토리 제거 →" >&2
  echo "             rmdir \"$DATASET_DIR\"" >&2
  echo "        3) 새 dataset 으로 시작 → 다시 실행 후 DATASET_REPO_ID 에 새 이름 입력" >&2
  exit 3
fi

DEFAULT_RESUME="false"
[[ -f "$DATASET_META" ]] && DEFAULT_RESUME="true"
RESUME="$(ask_choice RESUME "기존 dataset 에 이어붙일까요?" "$DEFAULT_RESUME" false true)"

# 가드 1.5: RESUME=true 인데 로컬 dataset 이 없음.
# prompt_history.sh 가 이전 세션의 HIST_RESUME=true 를 default 로 살려두기 때문에
# 새 DATASET_REPO_ID 로 시작하면서 RESUME 만 그대로 Enter 치면 이 분기로 빠진다.
# lerobot-record 의 resume 분기는 LeRobotDataset(...) 을 호출하고, __init__ 이
# self.root.mkdir(...) 으로 폴더부터 만든 뒤 Hub 로 가서 404 로 죽는다. 그 결과
# 빈 폴더만 남아 다음 실행에서 가드 1 에 걸린다. rest 전에 abort.
if [[ "$RESUME" == "true" && ! -f "$DATASET_META" ]]; then
  echo "[error] RESUME=true 인데 dataset 이 로컬에 없습니다: $DATASET_DIR" >&2
  echo "        이어붙일 대상이 없으므로 lerobot-record 가 Hub 로 가서 404 로 죽고," >&2
  echo "        그 과정에서 빈 dataset 폴더만 남깁니다." >&2
  echo "        prompt history(${PROMPT_HISTORY_FILE})에 저장된 이전 RESUME=true 가" >&2
  echo "        default 로 살아남았을 가능성이 큽니다. 아래 중 선택:" >&2
  echo "        1) 새 dataset 으로 시작 → 다시 실행 후 RESUME 에 false 선택" >&2
  echo "        2) 기존 dataset 에 이어붙이고 싶다면 → DATASET_REPO_ID 를 정확한 이름으로 입력" >&2
  exit 3
fi

# 가드 2: 정상 dataset(meta/info.json 존재) + RESUME=false 면 rest 전 abort.
if [[ -f "$DATASET_META" && "$RESUME" != "true" ]]; then
  echo "[error] dataset 이 이미 존재합니다: $DATASET_DIR" >&2
  echo "        RESUME=false 인 채 record 시작하면 lerobot-record 가 dataset 생성 단계에서 실패합니다." >&2
  echo "        rest 동작 후에 깨지므로 모터를 불필요하게 움직이게 됩니다. 아래 중 선택:" >&2
  echo "        1) 같은 dataset 에 이어 붙이려면 → 다시 실행 후 RESUME=true 선택" >&2
  echo "        2) 새 dataset 으로 시작하려면 → 다시 실행 후 DATASET_REPO_ID 에 새 이름 입력" >&2
  echo "        3) 기존 dataset 격리 후 같은 이름 재사용 →" >&2
  echo "             mv \"$DATASET_DIR\" \"${DATASET_DIR}.corrupt-\$(date +%Y%m%d-%H%M%S)\"" >&2
  exit 3
fi

SESSION_NAME="$(prompt_default "session name" "${SESSION_NAME:-bimanual_$(date +%Y%m%d_%H%M%S)}")"
SESSION_NOTES="$(prompt_default "notes (optional)" "${SESSION_NOTES:-}")"

# Preflight
echo
echo "==================================="
echo " Preflight"
echo "==================================="
echo "ports:"
echo "  ARM_LEFT_ROBOT_PORT  : $ARM_LEFT_ROBOT_PORT"
echo "  ARM_RIGHT_ROBOT_PORT : $ARM_RIGHT_ROBOT_PORT"
echo "  ARM_LEFT_TELEOP_PORT : $ARM_LEFT_TELEOP_PORT"
echo "  ARM_RIGHT_TELEOP_PORT: $ARM_RIGHT_TELEOP_PORT"
echo "cameras:"
echo "  HOST_WRIST_LEFT_DEVICE : $HOST_WRIST_LEFT_DEVICE"
echo "  HOST_WRIST_RIGHT_DEVICE: $HOST_WRIST_RIGHT_DEVICE"
echo "  HOST_FRONT_SERIAL      : ${HOST_FRONT_SERIAL:-auto}"
echo "calibration ids:"
echo "  bimanual_follower → ${BIMANUAL_FOLLOWER_ID}_{left,right}.json"
echo "  bimanual_leader   → ${BIMANUAL_LEADER_ID}_{left,right}.json"
echo
check_bimanual_preflight

# Summary
echo
echo "==================================="
echo " Session summary"
echo "==================================="
echo "dataset       : $DATASET_REPO_ID"
echo "task          : $SINGLE_TASK"
echo "episodes      : $NUM_EPISODES"
echo "record mode   : $RECORD_SESSION_MODE"
echo "reset window  : ${RESET_TIME_S}s"
echo "resume        : $RESUME"
echo "session name  : $SESSION_NAME"
[[ -n "$SESSION_NOTES" ]] && echo "notes         : $SESSION_NOTES"
echo
read -r -p "위 설정으로 양팔 record 를 시작하려면 RUN 입력: " confirm
if [[ "${confirm^^}" != "RUN" ]]; then
  echo "[cancel] record 를 시작하지 않았습니다."
  exit 0
fi

# Initial prep: 양팔 rest (receiver → source)
echo
echo "==================================="
echo " Initial prep — bimanual goto_rest"
echo "==================================="
if [[ "${REST_WIGGLE_ENABLED:-false}" == "true" ]]; then
  goto_rest_bimanual prep || exit $?
else
  echo "[rest] wiggle 건너뜀 (REST_WIGGLE_ENABLED=false)"
  goto_rest_bimanual prep || exit $?
fi

# Record
echo
echo "==================================="
echo " Bimanual record start"
echo "==================================="
set +e
run_bimanual_record
status=$?
set -e

append_session_note "$status"
echo "[done] exit=$status"
exit "$status"
