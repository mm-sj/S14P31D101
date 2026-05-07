#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ROBOT_ENV="$ROOT_DIR/config/lerobot/robot.env"
EVAL_ENV="${EVAL_ENV:-}"
LEADER_REST_POSE="$ROOT_DIR/config/lerobot/leader_rest_pose.json"
FOLLOWER_REST_POSE="$ROOT_DIR/config/lerobot/follower_rest_pose.json"
DEFAULT_CALIBRATION_DIR="$ROOT_DIR/calibration/lerobot/shared"
SELECTED_SIDE=""

cd "$ROOT_DIR"

# === Profile selection helpers ===
list_eval_profiles() {
  local f
  for f in "$ROOT_DIR/config/lerobot"/eval*.env; do
    [[ -f "$f" ]] || continue
    printf '%s\n' "$f"
  done
}

profile_description() {
  local file="$1"
  grep -m1 -E '^# ' "$file" 2>/dev/null | sed 's/^# //'
}

resolve_profile_arg() {
  local arg="$1"
  local candidate
  for candidate in \
    "$arg" \
    "$ROOT_DIR/$arg" \
    "$ROOT_DIR/config/lerobot/eval_${arg}.env" \
    "$ROOT_DIR/config/lerobot/eval${arg}.env"; do
    if [[ -f "$candidate" ]]; then
      printf '%s' "$candidate"
      return 0
    fi
  done
  return 1
}

interactive_pick_profile() {
  local -a profiles=()
  mapfile -t profiles < <(list_eval_profiles)
  if [[ "${#profiles[@]}" -eq 0 ]]; then
    echo "[error] config/lerobot/ 에 eval*.env 파일이 없습니다." >&2
    return 2
  fi

  echo "사용 가능한 policy profile:" >&2
  local i name desc
  for ((i=0; i<${#profiles[@]}; i++)); do
    name="$(basename "${profiles[$i]}")"
    desc="$(profile_description "${profiles[$i]}")"
    if [[ -n "$desc" ]]; then
      printf '  %d) %-28s  %s\n' "$((i+1))" "$name" "$desc" >&2
    else
      printf '  %d) %s\n' "$((i+1))" "$name" >&2
    fi
  done

  local choice
  if ! read -r -p "선택 [1-${#profiles[@]}] (기본 1): " choice; then
    echo >&2
    echo "[abort] profile 선택을 취소했습니다." >&2
    return 130
  fi
  choice="${choice:-1}"
  if ! [[ "$choice" =~ ^[0-9]+$ ]] || (( choice < 1 || choice > ${#profiles[@]} )); then
    echo "[error] 잘못된 선택: $choice" >&2
    return 2
  fi
  printf '%s' "${profiles[$((choice-1))]}"
}

print_usage() {
  cat <<EOF
사용법:
  $(basename "$0") [PROFILE]
  $(basename "$0") --list
  EVAL_ENV=config/lerobot/<file>.env $(basename "$0")

PROFILE:
  eval 설정 파일의 단축명 또는 경로.
  단축명은 config/lerobot/eval_<PROFILE>.env 로 매핑됩니다.
  예) keys_left  -> config/lerobot/eval_keys_left.env
       buds_left -> config/lerobot/eval_buds_left.env

옵션:
  -l, --list   사용 가능한 profile 파일 목록 출력 후 종료
  -h, --help   이 도움말 출력 후 종료

PROFILE 도 EVAL_ENV 도 없으면 인터랙티브 메뉴가 열립니다.
EOF
}

# === Argument parsing ===
PROFILE_ARG=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    -l|--list)
      list_eval_profiles
      exit 0
      ;;
    -h|--help)
      print_usage
      exit 0
      ;;
    --)
      shift
      break
      ;;
    -*)
      echo "[error] 알 수 없는 옵션: $1" >&2
      print_usage >&2
      exit 2
      ;;
    *)
      if [[ -n "$PROFILE_ARG" ]]; then
        echo "[error] PROFILE 인자는 하나만 지정할 수 있습니다: '$PROFILE_ARG' vs '$1'" >&2
        exit 2
      fi
      PROFILE_ARG="$1"
      shift
      ;;
  esac
done

# === Resolve EVAL_ENV ===
# 우선순위: 1) PROFILE 인자  2) EVAL_ENV 환경변수  3) 인터랙티브 메뉴(TTY)  4) 기본 eval.env
if [[ -n "$PROFILE_ARG" ]]; then
  if ! EVAL_ENV="$(resolve_profile_arg "$PROFILE_ARG")"; then
    echo "[error] '$PROFILE_ARG' 에 해당하는 eval env 파일을 찾을 수 없습니다." >&2
    echo "        $(basename "$0") --list 로 사용 가능한 profile 을 확인하세요." >&2
    exit 2
  fi
elif [[ -z "$EVAL_ENV" ]]; then
  if [[ -t 0 ]]; then
    EVAL_ENV="$(interactive_pick_profile)" || exit $?
    [[ -n "$EVAL_ENV" ]] || exit 2
  else
    EVAL_ENV="$ROOT_DIR/config/lerobot/eval.env"
  fi
fi
export EVAL_ENV
echo "[eval] EVAL_ENV=$EVAL_ENV"

if ! command -v uv >/dev/null 2>&1; then
  echo "uv command not found."
  echo "먼저 ./scripts/bootstrap.sh 를 실행하세요."
  exit 1
fi

if [[ ! -f "$ROBOT_ENV" ]]; then
  echo "robot 설정 파일이 없습니다: $ROBOT_ENV"
  echo "  cp config/lerobot/robot.env.example config/lerobot/robot.env"
  echo "  그런 다음 RealSense serial과 wrist camera by-path를 실제 장비에 맞게 수정하세요."
  exit 1
fi

if [[ ! -f "$EVAL_ENV" ]]; then
  echo "eval 설정 파일이 없습니다: $EVAL_ENV"
  echo "  cp config/lerobot/eval.env.example config/lerobot/eval.env"
  echo "  또는: ./scripts/lerobot/32_run_policy.sh keys_left"
  echo "  목록: ./scripts/lerobot/32_run_policy.sh --list"
  exit 1
fi

# === E-STOP file (em 워크트리 root, network/server.py 와 동일 경로) ===
ESTOP_FILE="$ROOT_DIR/../.estop"

# E-STOP 검출 헬퍼.
# 진입 시점 stale 거부와 preflight/camera/prep 사이 race guard 양쪽에서 사용.
# - stage : 메시지용 단계 이름
# - code  : 종료 코드 (생략 시 3 = E-STOP 감지)
#   * 진입 시점은 사전 검증 실패라 2 로 호출
#   * 그 외(preflight/camera/prep)는 3 (E-STOP) 으로 호출
# FINAL_PARK_DONE 은 여기서 설정하지 않는다. 호출 위치들이 모두
# FINAL_PARK_ARMED=false 상태라 on_exit 의 final_park 가 자동 우회되기 때문.
check_estop_or_exit() {
  local stage="$1"
  local code="${2:-3}"
  if [[ -f "$ESTOP_FILE" ]]; then
    echo "[estop] E-STOP 파일 감지: $ESTOP_FILE" >&2
    echo "[estop] $stage 단계 차단. 하드웨어 / 모터 상태를 확인한 뒤 제거:" >&2
    echo "          rm \"$ESTOP_FILE\"" >&2
    exit "$code"
  fi
}

# 진입 시점 stale .estop 거부.
# server.py 의 e_stop_resume 가 unlink 하지 않은 상태에서 CLI 단독 실행하면
# 추론 루프 .estop watch 가 즉시 자살시키므로, 명시적으로 거부하고
# 사용자가 하드웨어 상태 확인 후 직접 unlink 하도록 안내한다.
check_estop_or_exit "entry" 2

# === returncode 정의 ===
# 0   : 정상 종료 (모든 episode 완료)
# 1   : 정책 자체 실패 또는 set -e fall-through
# 2   : 사전 검증 실패 (uv / robot.env / eval.env / EVAL_WRIST_*_DEVICE / stale .estop)
# 3   : E-STOP 감지로 즉시 종료 (.estop watch + preflight 사이 race guard, 본 PR 구현)
# 130 : SIGINT (Ctrl+C, abort_now)

COMMAND_OVERRIDE_NAMES=(
  POLICY_REPO_ID
  POLICY_TYPE
  EVAL_DATASET_REPO_ID
  EVAL_DATASET_ROOT
  EVAL_DATASET_PREFIX
  SINGLE_TASK
  NUM_EPISODES
  FPS
  EPISODE_TIME_S
  RESET_TIME_S
  PUSH_EVAL_TO_HUB
  AUTO_REST_MOVES
  REST_MAX_START_DELTA_DEG
  REST_MAX_FOLLOWING_ERROR_DEG
  MANAGE_ZMQ_RELAYS
  ZMQ_WAIT_TIMEOUT_S
  EVAL_CAMERA_BACKEND
  EVAL_FRONT_SERIAL
  EVAL_FRONT_WIDTH
  EVAL_FRONT_HEIGHT
  EVAL_FRONT_FPS
  EVAL_FRONT_WARMUP_S
  EVAL_FRONT_USE_DEPTH
  EVAL_WRIST_LEFT_DEVICE
  EVAL_WRIST_LEFT_WIDTH
  EVAL_WRIST_LEFT_HEIGHT
  EVAL_WRIST_LEFT_FPS
  EVAL_WRIST_LEFT_WARMUP_S
  EVAL_WRIST_LEFT_FOURCC
  EVAL_WRIST_LEFT_BACKEND
  EVAL_WRIST_RIGHT_DEVICE
  EVAL_WRIST_RIGHT_WIDTH
  EVAL_WRIST_RIGHT_HEIGHT
  EVAL_WRIST_RIGHT_FPS
  EVAL_WRIST_RIGHT_WARMUP_S
  EVAL_WRIST_RIGHT_FOURCC
  EVAL_WRIST_RIGHT_BACKEND
  ROBOT_CAMERAS_DIRECT
  ROBOT_CAMERAS_ZMQ
  EVAL_ASSUME_YES
  AUX_CAMERA_ARM_ENABLE
  AUX_CAMERA_ARM_SIDE
  AUX_CAMERA_ARM_HOLD
  AUX_CAMERA_SETUP_WAIT_S
  AUX_CAMERA_POSE_PATH
  EVAL_LOG_DIR
  EVAL_DEBUG_TIMING
  EVAL_DEBUG_ACTIONS
  EVAL_ACTION_LOG_EVERY
  EVAL_ACTION_LOG_SNAPSHOT_EVERY
)
declare -A COMMAND_OVERRIDES=()
for name in "${COMMAND_OVERRIDE_NAMES[@]}"; do
  if [[ -v "$name" ]]; then
    COMMAND_OVERRIDES["$name"]="${!name}"
  fi
done

set -a
# shellcheck disable=SC1090
source "$ROBOT_ENV"
# shellcheck disable=SC1090
source "$EVAL_ENV"
set +a
for name in "${COMMAND_OVERRIDE_NAMES[@]}"; do
  if [[ -v "COMMAND_OVERRIDES[$name]" ]]; then
    export "$name=${COMMAND_OVERRIDES[$name]}"
  fi
done

# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/lib/common_env.sh"

SELECTED_SIDE="$(resolve_selected_side "${ARM_SIDE:-}" || true)"
if [[ -n "${ARM_SIDES:-}" && -z "$SELECTED_SIDE" ]]; then
  echo "policy 추론은 한 번에 한 side만 실행합니다. ARM_SIDE=left 또는 ARM_SIDE=right 로 지정하세요."
  exit 2
fi
if [[ -n "$SELECTED_SIDE" ]]; then
  export_side_runtime_env "$SELECTED_SIDE"
  LEADER_REST_POSE="$ROOT_DIR/config/lerobot/leader_${SELECTED_SIDE}_rest_pose.json"
  FOLLOWER_REST_POSE="$ROOT_DIR/config/lerobot/follower_${SELECTED_SIDE}_rest_pose.json"
fi

resolve_realsense_serial() {
  local serial="${1:-auto}"
  if [[ -z "$serial" ]]; then
    serial="auto"
  fi
  if [[ "$serial" != "auto" ]]; then
    printf '%s' "$serial"
    return 0
  fi

  uv run python - <<'PY'
import sys
import pyrealsense2 as rs

ctx = rs.context()
serials = [dev.get_info(rs.camera_info.serial_number) for dev in ctx.devices]
if len(serials) != 1:
    print(
        f"[error] EVAL_FRONT_SERIAL=auto requires exactly one RealSense, found {len(serials)}: {serials}",
        file=sys.stderr,
    )
    raise SystemExit(2)
print(serials[0])
PY
}

build_direct_robot_cameras() {
  local front_serial
  front_serial="$(resolve_realsense_serial "${EVAL_FRONT_SERIAL:-auto}")"
  if [[ -z "$front_serial" ]]; then
    echo "[error] RealSense serial을 확인하지 못했습니다. EVAL_FRONT_SERIAL 값을 직접 지정하세요." >&2
    return 2
  fi

  : "${EVAL_WRIST_LEFT_DEVICE:?EVAL_WRIST_LEFT_DEVICE is required for direct camera backend}"

  # no-wrist-right policy 분기.
  # AUX_CAMERA_ARM_ENABLE=false + CAMERA_MODE=front_wrist_left 일 때만 wrist_right
  # 카메라를 require/JSON 에서 제외한다. 학습 시 카메라 구성과 정확히 일치시키기 위함.
  # 호출자: server.py(71), gpu/policy_runner.py(82), 33_run_policy_no_wrist_right.sh.
  # record/replay 스크립트는 32_run_policy.sh 를 호출하지 않으므로 영향 없음.
  local wrist_right_active=true
  if [[ "${AUX_CAMERA_ARM_ENABLE:-true}" == "false" && "${CAMERA_MODE:-}" == "front_wrist_left" ]]; then
    wrist_right_active=false
  fi

  if [[ "$wrist_right_active" == "true" ]]; then
    : "${EVAL_WRIST_RIGHT_DEVICE:?EVAL_WRIST_RIGHT_DEVICE is required for direct camera backend}"
  fi

  if [[ "$EVAL_WRIST_LEFT_DEVICE" == *"REPLACE_WITH"* ]]; then
    echo "[error] robot.env 의 wrist_left camera device placeholder를 실제 /dev/v4l/by-path 값으로 바꾸세요." >&2
    echo "        EVAL_WRIST_LEFT_DEVICE=${EVAL_WRIST_LEFT_DEVICE}" >&2
    return 2
  fi
  if [[ "$wrist_right_active" == "true" && "$EVAL_WRIST_RIGHT_DEVICE" == *"REPLACE_WITH"* ]]; then
    echo "[error] robot.env 의 wrist_right camera device placeholder를 실제 /dev/v4l/by-path 값으로 바꾸세요." >&2
    echo "        EVAL_WRIST_RIGHT_DEVICE=${EVAL_WRIST_RIGHT_DEVICE}" >&2
    return 2
  fi

  local cameras_json
  printf -v cameras_json '{ front: {type: intelrealsense, serial_number_or_name: "%s", width: %s, height: %s, fps: %s, warmup_s: %s, use_depth: %s}, wrist_left: {type: opencv, index_or_path: "%s", width: %s, height: %s, fps: %s, warmup_s: %s, fourcc: "%s", backend: %s}' \
    "$front_serial" \
    "${EVAL_FRONT_WIDTH:-640}" "${EVAL_FRONT_HEIGHT:-480}" "${EVAL_FRONT_FPS:-15}" "${EVAL_FRONT_WARMUP_S:-3}" "${EVAL_FRONT_USE_DEPTH:-false}" \
    "$EVAL_WRIST_LEFT_DEVICE" "${EVAL_WRIST_LEFT_WIDTH:-640}" "${EVAL_WRIST_LEFT_HEIGHT:-480}" "${EVAL_WRIST_LEFT_FPS:-30}" "${EVAL_WRIST_LEFT_WARMUP_S:-1}" "${EVAL_WRIST_LEFT_FOURCC:-MJPG}" "${EVAL_WRIST_LEFT_BACKEND:-200}"

  if [[ "$wrist_right_active" == "true" ]]; then
    local wrist_right_part
    printf -v wrist_right_part ', wrist_right: {type: opencv, index_or_path: "%s", width: %s, height: %s, fps: %s, warmup_s: %s, fourcc: "%s", backend: %s}' \
      "$EVAL_WRIST_RIGHT_DEVICE" "${EVAL_WRIST_RIGHT_WIDTH:-640}" "${EVAL_WRIST_RIGHT_HEIGHT:-480}" "${EVAL_WRIST_RIGHT_FPS:-30}" "${EVAL_WRIST_RIGHT_WARMUP_S:-1}" "${EVAL_WRIST_RIGHT_FOURCC:-MJPG}" "${EVAL_WRIST_RIGHT_BACKEND:-200}"
    cameras_json+="$wrist_right_part"
  fi

  cameras_json+='}'
  printf '%s' "$cameras_json"
}

select_robot_cameras() {
  EVAL_CAMERA_BACKEND="${EVAL_CAMERA_BACKEND:-direct}"
  case "$EVAL_CAMERA_BACKEND" in
    direct)
      if [[ -n "${ROBOT_CAMERAS_DIRECT:-}" ]]; then
        ROBOT_CAMERAS="$ROBOT_CAMERAS_DIRECT"
      else
        ROBOT_CAMERAS="$(build_direct_robot_cameras)"
      fi
      if [[ -z "$ROBOT_CAMERAS" || "$ROBOT_CAMERAS" == *'serial_number_or_name: ""'* ]]; then
        echo "[error] direct ROBOT_CAMERAS 생성 실패: RealSense serial이 비어 있습니다." >&2
        echo "        .venv/bin/python -c 'import pyrealsense2 as rs; ctx=rs.context(); print([d.get_info(rs.camera_info.serial_number) for d in ctx.devices])'" >&2
        return 2
      fi
      MANAGE_ZMQ_RELAYS=false
      ;;
    zmq)
      if [[ -n "${ROBOT_CAMERAS_ZMQ:-}" ]]; then
        ROBOT_CAMERAS="$ROBOT_CAMERAS_ZMQ"
      elif [[ -z "${ROBOT_CAMERAS:-}" ]]; then
        echo "[error] EVAL_CAMERA_BACKEND=zmq 이지만 ROBOT_CAMERAS_ZMQ/ROBOT_CAMERAS 가 비어 있습니다." >&2
        return 2
      fi
      ;;
    *)
      echo "[error] 알 수 없는 EVAL_CAMERA_BACKEND: $EVAL_CAMERA_BACKEND (direct|zmq)" >&2
      return 2
      ;;
  esac
  export EVAL_CAMERA_BACKEND ROBOT_CAMERAS MANAGE_ZMQ_RELAYS
}
select_robot_cameras

validate_direct_camera_devices() {
  if [[ "${EVAL_CAMERA_BACKEND:-direct}" != "direct" ]]; then
    return 0
  fi

  # no-wrist-right policy 분기 (build_direct_robot_cameras 와 동일 조건).
  local wrist_right_active=true
  if [[ "${AUX_CAMERA_ARM_ENABLE:-true}" == "false" && "${CAMERA_MODE:-}" == "front_wrist_left" ]]; then
    wrist_right_active=false
  fi

  local ok=true
  local label device
  for label in wrist_left wrist_right; do
    if [[ "$label" == "wrist_right" && "$wrist_right_active" == "false" ]]; then
      echo "[camera] wrist_right: skipped (no-wrist-right policy)"
      continue
    fi
    case "$label" in
      wrist_left) device="${EVAL_WRIST_LEFT_DEVICE:-}" ;;
      wrist_right) device="${EVAL_WRIST_RIGHT_DEVICE:-}" ;;
    esac
    if [[ -z "$device" ]]; then
      echo "[camera][error] ${label} device가 비어 있습니다." >&2
      ok=false
      continue
    fi
    if [[ ! -e "$device" ]]; then
      echo "[camera][error] ${label} device가 존재하지 않습니다: $device" >&2
      ok=false
      continue
    fi
    echo "[camera] ${label}: $device -> $(readlink -f "$device" 2>/dev/null || printf '%s' "$device")"
  done

  if [[ "$ok" != "true" ]]; then
    echo "[camera][hint] 현재 사용 가능한 by-path:" >&2
    ls -l /dev/v4l/by-path 2>/dev/null >&2 || echo "  /dev/v4l/by-path 를 찾을 수 없습니다." >&2
    echo "[camera][hint] 카메라가 바뀌었으면 아래로 다시 식별하세요:" >&2
    echo "  ./scripts/lerobot/diagnostics/identify_wrist_cameras.py" >&2
    return 2
  fi
}

# eval 전용 dataset 이름 생성 (record helper 와 분리하여 자체 prefix 사용)
generate_eval_dataset_repo_id() {
  if [[ -n "${EVAL_DATASET_REPO_ID:-}" ]]; then
    return 0
  fi
  if [[ -z "${EVAL_DATASET_PREFIX:-}" ]]; then
    echo "[error] EVAL_DATASET_REPO_ID 가 비어 있고 EVAL_DATASET_PREFIX 도 없습니다."
    echo "  config/lerobot/eval.env 에 EVAL_DATASET_PREFIX 를 설정하거나,"
    echo "  EVAL_DATASET_REPO_ID=team_em/<dataset_name> 으로 명시하세요."
    exit 2
  fi
  local suffix
  suffix="$(date +%Y%m%d_%H%M%S)"
  EVAL_DATASET_REPO_ID="${EVAL_DATASET_PREFIX%_}_${suffix}"
  export EVAL_DATASET_REPO_ID
  echo "[eval] generated EVAL_DATASET_REPO_ID=${EVAL_DATASET_REPO_ID}"
}
generate_eval_dataset_repo_id
eval_dataset_name="${EVAL_DATASET_REPO_ID##*/}"
if [[ "$eval_dataset_name" != eval_* ]]; then
  echo "[error] policy 실행 결과 dataset 이름은 eval_ 로 시작해야 합니다: ${EVAL_DATASET_REPO_ID}" >&2
  echo "        예: EVAL_DATASET_PREFIX=team_em/eval_pen" >&2
  exit 2
fi
AUTO_REST_MOVES="${AUTO_REST_MOVES:-false}"

if [[ "$AUTO_REST_MOVES" == "true" ]]; then
  if [[ ! -f "$FOLLOWER_REST_POSE" ]]; then
    echo "follower rest pose json 이 없습니다: $FOLLOWER_REST_POSE"
    echo "먼저 ./scripts/lerobot/13_capture_rest_pose.sh ${SELECTED_SIDE:+--side $SELECTED_SIDE }follower 로 rest 자세를 캡처하세요."
    exit 1
  fi

  # goto_rest.py 는 현재 leader/follower를 함께 다루므로 자동 rest를 켤 때만 leader pose도 요구합니다.
  if [[ ! -f "$LEADER_REST_POSE" ]]; then
    echo "leader rest pose json 이 없습니다: $LEADER_REST_POSE"
    echo "먼저 ./scripts/lerobot/13_capture_rest_pose.sh ${SELECTED_SIDE:+--side $SELECTED_SIDE }leader 로 rest 자세를 캡처하세요."
    exit 1
  fi
fi

export HF_LEROBOT_CALIBRATION="${HF_LEROBOT_CALIBRATION:-$DEFAULT_CALIBRATION_DIR}"
REALSENSE_ZMQ_PORT="${REALSENSE_ZMQ_PORT:-5555}"
REALSENSE_ZMQ_CAMERA_NAME="${REALSENSE_ZMQ_CAMERA_NAME:-front}"
SIDE_ZMQ_PORT="${SIDE_ZMQ_PORT:-5556}"
SIDE_ZMQ_CAMERA_NAME="${SIDE_ZMQ_CAMERA_NAME:-side}"
ZMQ_WAIT_TIMEOUT_S="${ZMQ_WAIT_TIMEOUT_S:-8}"
MANAGE_ZMQ_RELAYS="${MANAGE_ZMQ_RELAYS:-true}"
AUTO_REST_MOVES="${AUTO_REST_MOVES:-false}"
RELAY_PIDS=()
RELAY_LOG_DIR=""
AUX_CAMERA_PID=""

: "${ROBOT_TYPE:?ROBOT_TYPE is required}"
: "${ROBOT_PORT:?ROBOT_PORT is required}"
: "${ROBOT_ID:?ROBOT_ID is required}"
: "${POLICY_REPO_ID:?POLICY_REPO_ID is required (예: ssafy-d101/pen_v1_act_v1)}"
: "${EVAL_DATASET_REPO_ID:?EVAL_DATASET_REPO_ID is required}"
: "${SINGLE_TASK:?SINGLE_TASK is required}"
: "${NUM_EPISODES:?NUM_EPISODES is required}"
: "${FPS:?FPS is required}"
: "${EPISODE_TIME_S:?EPISODE_TIME_S is required}"
: "${RESET_TIME_S:?RESET_TIME_S is required}"

# === 안전 확인 ===
if [[ "${EVAL_ASSUME_YES:-false}" != "true" ]]; then
  echo "================================================================"
  echo " [danger] 학습된 policy가 follower arm을 직접 제어합니다."
  echo
  echo "   policy        : ${POLICY_REPO_ID}"
  echo "   robot side    : ${SELECTED_SIDE:-(unspecified)}"
  echo "   camera backend: ${EVAL_CAMERA_BACKEND}"
  echo "   eval dataset  : ${EVAL_DATASET_REPO_ID}"
  echo "   episodes      : ${NUM_EPISODES} x ${EPISODE_TIME_S}s"
  echo
  echo " 카메라 위치/조명/펜 위치가 학습 시점과 비슷한지 확인하세요."
  echo " 비정상 동작이 보이면 즉시 Ctrl+C 로 중단하세요."
  echo "================================================================"
  read -r -p "계속하려면 RUN 을 입력하세요: " confirm
  if [[ "$confirm" != "RUN" ]]; then
    echo "[abort] policy 추론을 취소했습니다."
    exit 130
  fi
fi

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

opposite_side() {
  case "$1" in
    left) printf '%s\n' "right" ;;
    right) printf '%s\n' "left" ;;
    *) return 1 ;;
  esac
}

cleanup_aux_camera_arm() {
  if [[ -n "$AUX_CAMERA_PID" ]] && kill -0 "$AUX_CAMERA_PID" 2>/dev/null; then
    kill "$AUX_CAMERA_PID" 2>/dev/null || true
    wait "$AUX_CAMERA_PID" 2>/dev/null || true
  fi
  AUX_CAMERA_PID=""
}

setup_aux_camera_arm() {
  if [[ "${AUX_CAMERA_ARM_ENABLE:-false}" != "true" ]]; then
    return 0
  fi
  if [[ -z "$SELECTED_SIDE" ]]; then
    echo "[aux_camera] selected side가 없어 보조 카메라 팔 setup을 건너뜁니다."
    return 0
  fi

  local aux_side="${AUX_CAMERA_ARM_SIDE:-}"
  if [[ -z "$aux_side" || "$aux_side" == "opposite" ]]; then
    aux_side="$(opposite_side "$SELECTED_SIDE")"
  else
    aux_side="$(normalize_side_input "$aux_side")"
  fi
  if [[ "$aux_side" == "$SELECTED_SIDE" ]]; then
    echo "[aux_camera] active side와 aux side가 같아 보조 카메라 팔 setup을 건너뜁니다: $aux_side"
    return 0
  fi

  local pose_path="${AUX_CAMERA_POSE_PATH:-$ROOT_DIR/config/lerobot/follower_${aux_side}_camera_aux_pose.json}"
  if [[ "$pose_path" != /* ]]; then
    pose_path="$ROOT_DIR/$pose_path"
  fi
  if [[ ! -f "$pose_path" ]]; then
    echo "[aux_camera] camera_aux pose json 이 없습니다: $pose_path"
    echo "             먼저 ./scripts/lerobot/17_capture_camera_aux_pose.sh --side $aux_side 를 실행하거나 AUX_CAMERA_POSE_PATH 를 확인하세요."
    return 1
  fi

  local -a aux_cmd=(
    uv run python scripts/lerobot/calibration/internal/goto_follower_pose.py
    --pose "$pose_path"
  )
  if [[ "${AUX_CAMERA_ARM_HOLD:-true}" == "true" ]]; then
    aux_cmd+=(--hold)
  fi

  echo "[aux_camera] ${aux_side} follower를 camera_aux 자세로 이동합니다."
  (
    export_side_runtime_env "$aux_side"
    "${aux_cmd[@]}"
  ) &
  AUX_CAMERA_PID=$!
  sleep "${AUX_CAMERA_SETUP_WAIT_S:-4}"
  if ! kill -0 "$AUX_CAMERA_PID" 2>/dev/null; then
    echo "[aux_camera] camera_aux 이동 프로세스가 바로 종료되었습니다."
    wait "$AUX_CAMERA_PID" 2>/dev/null || true
    AUX_CAMERA_PID=""
    return 1
  fi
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
  LEROBOT_CAMERA_ENV="$ROBOT_ENV" "$ROOT_DIR/scripts/lerobot/relay/run_zmq_relay.sh" "$camera_key" >"$relay_log" 2>&1 &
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

print_policy_preflight() {
  uv run python - "$POLICY_REPO_ID" <<'PY'
from __future__ import annotations

import json
import sys
from pathlib import Path

from huggingface_hub import snapshot_download

policy_path = sys.argv[1]
print(f"[policy] repo: {policy_path}")
cache_path = None

try:
    cache_path = Path(snapshot_download(repo_id=policy_path, repo_type="model", local_files_only=True))
    print(f"[policy] cache: {cache_path}")
    for name in ("config.json", "preprocessor_config.json", "model.safetensors", "model.pt"):
        path = cache_path / name
        if path.exists():
            size_mb = path.stat().st_size / 1024 / 1024
            print(f"[policy] file: {name} ({size_mb:.1f} MiB)")
except Exception as exc:
    print(f"[policy][warn] local cache lookup failed: {type(exc).__name__}: {exc}")
    print("[policy][warn] LeRobot may download the model during startup if network/auth is available.")

try:
    config_path = cache_path / "config.json" if cache_path is not None else None
    if config_path is None or not config_path.exists():
        raise FileNotFoundError("config.json not found in local cache")
    cfg = json.loads(config_path.read_text())
except Exception as exc:
    print(f"[policy][warn] raw config read failed: {type(exc).__name__}: {exc}")
    raise SystemExit(0)

print(f"[policy] type: {cfg.get('type')}")
print(f"[policy] device: {cfg.get('device')}")
for attr in ("chunk_size", "n_action_steps", "n_obs_steps", "temporal_ensemble_coeff"):
    if attr in cfg:
        print(f"[policy] {attr}: {cfg.get(attr)}")

input_features = cfg.get("input_features")
output_features = cfg.get("output_features")
if input_features is not None:
    print("[policy] input_features:")
    for key, value in input_features.items():
        print(f"  - {key}: {value}")
if output_features is not None:
    print("[policy] output_features:")
    for key, value in output_features.items():
        print(f"  - {key}: {value}")

try:
    print(f"[policy] config json keys: {sorted(cfg)[:12]}")
except Exception:
    pass
PY
}

: "${EPISODE_REMINDER_INTERVAL_S:=5}"
: "${EPISODE_WARN_AFTER_S:=20}"

CMD_PID=""
TIMER_PID=""
LOG_PIPE=""
LOG_TMP_DIR=""
RUN_LOG_FILE=""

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
      echo "[warn] ${elapsed}s 경과. 비정상 동작이면 Ctrl+C 로 중단하세요."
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
  if [[ -n "$LOG_TMP_DIR" ]] && [[ -d "$LOG_TMP_DIR" ]]; then
    rm -rf "$LOG_TMP_DIR"
  fi
  LOG_TMP_DIR=""
  LOG_PIPE=""
}

abort_now() {
  echo
  echo "[abort] Ctrl+C 감지. 즉시 종료합니다."
  echo "[abort] 자동 rest 이동은 실행하지 않습니다. 필요하면 나중에 14_rest_test.sh 를 수동 실행하세요."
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
  cleanup_aux_camera_arm
  cleanup_zmq_relays
}
trap on_exit EXIT
trap abort_now INT TERM

PUSH_TO_HUB="${PUSH_EVAL_TO_HUB:-false}"
EVAL_LOG_DIR="${EVAL_LOG_DIR:-$ROOT_DIR/outputs/policy_eval_logs}"
mkdir -p "$EVAL_LOG_DIR"
RUN_LOG_FILE="$EVAL_LOG_DIR/$(date +%Y%m%d_%H%M%S)_${eval_dataset_name}.log"
RUN_RAW_LOG_FILE="${RUN_LOG_FILE%.log}.raw.log"
export LEROBOT_RECORD_TIMING="${EVAL_DEBUG_TIMING:-${LEROBOT_RECORD_TIMING:-false}}"
export LEROBOT_ACTION_LOG="${EVAL_DEBUG_ACTIONS:-${LEROBOT_ACTION_LOG:-false}}"
export LEROBOT_ACTION_LOG_EVERY="${EVAL_ACTION_LOG_EVERY:-${LEROBOT_ACTION_LOG_EVERY:-10}}"
export LEROBOT_ACTION_LOG_SNAPSHOT_EVERY="${EVAL_ACTION_LOG_SNAPSHOT_EVERY:-${LEROBOT_ACTION_LOG_SNAPSHOT_EVERY:-30}}"
export LEROBOT_ACTION_RAW_LOG_FILE="$RUN_RAW_LOG_FILE"

BASE_CMD=(
  uv
  run
  python
  scripts/lerobot/runtime/record_with_safety.py
  "--robot.type=${ROBOT_TYPE}"
  "--robot.port=${ROBOT_PORT}"
  "--robot.id=${ROBOT_ID}"
  "--policy.path=${POLICY_REPO_ID}"
  "--dataset.repo_id=${EVAL_DATASET_REPO_ID}"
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

# AI 예측 outlier 대비 — joint별 1 step당 최대 이동량 제한
# robot.env 의 MAX_RELATIVE_TARGET (기본 10) 를 그대로 사용.
if [[ -n "${MAX_RELATIVE_TARGET:-}" ]]; then
  BASE_CMD+=("--robot.max_relative_target=${MAX_RELATIVE_TARGET}")
fi

if [[ -n "${EVAL_DATASET_ROOT:-}" ]]; then
  BASE_CMD+=("--dataset.root=${EVAL_DATASET_ROOT}")
fi

if [[ -n "${DISPLAY_DATA:-}" ]]; then
  BASE_CMD+=("--display_data=${DISPLAY_DATA}")
fi

echo
echo "=== Eval preflight ==="
echo "[log] run log: $RUN_LOG_FILE"
{
  echo "# policy eval log"
  echo "timestamp=$(date -Is)"
  echo "eval_env=$EVAL_ENV"
  echo "policy_repo_id=$POLICY_REPO_ID"
  echo "robot_side=${SELECTED_SIDE:-}"
  echo "camera_backend=$EVAL_CAMERA_BACKEND"
  echo "eval_dataset_repo_id=$EVAL_DATASET_REPO_ID"
  echo "fps=$FPS"
  echo "episode_time_s=$EPISODE_TIME_S"
  echo "debug_timing=$LEROBOT_RECORD_TIMING"
  echo "debug_actions=$LEROBOT_ACTION_LOG"
  echo "action_log_every=$LEROBOT_ACTION_LOG_EVERY"
  echo "action_log_snapshot_every=$LEROBOT_ACTION_LOG_SNAPSHOT_EVERY"
  echo "raw_action_log=$RUN_RAW_LOG_FILE"
  echo
} >"$RUN_LOG_FILE"
{
  echo "# full per-step action/motor log"
  echo "timestamp=$(date -Is)"
  echo "policy_repo_id=$POLICY_REPO_ID"
  echo "eval_dataset_repo_id=$EVAL_DATASET_REPO_ID"
  echo
} >"$RUN_RAW_LOG_FILE"
exec > >(tee -a "$RUN_LOG_FILE") 2>&1

check_estop_or_exit "policy preflight"
echo
echo "=== Policy preflight ==="
print_policy_preflight

check_estop_or_exit "camera preflight"
echo
echo "=== Camera preflight ==="
validate_direct_camera_devices
setup_aux_camera_arm
wait_for_robot_cameras

check_estop_or_exit "initial prep"
echo
echo "=== Initial prep (goto rest) ==="
if [[ -n "$SELECTED_SIDE" ]]; then
  echo "[info] selected side: $SELECTED_SIDE"
fi
if [[ "$AUTO_REST_MOVES" == "true" ]]; then
  goto_rest prep
  FINAL_PARK_ARMED=true
  echo "[prep] 초기 rest 이동 완료. 첫 episode 시작 가능합니다."
else
  echo "[safe] AUTO_REST_MOVES=false 이므로 초기 prep 이동을 건너뜁니다."
  echo "[safe] 필요하면 직접 실행하세요:"
  echo "       ./scripts/lerobot/14_rest_test.sh ${SELECTED_SIDE:+--side $SELECTED_SIDE }prep"
fi

for ((i=1; i<=NUM_EPISODES; i++)); do
  echo
  echo "==================================="
  echo " Policy episode ${i} / ${NUM_EPISODES}"
  echo " policy: ${POLICY_REPO_ID}"
  echo "==================================="

  if [[ $i -gt 1 ]]; then
    RESUME_FLAG="--resume=true"
  else
    RESUME_FLAG="--resume=false"
  fi

  CMD=("${BASE_CMD[@]}" "$RESUME_FLAG")
  printf 'Running:'
  printf ' %q' "${CMD[@]}"
  printf '\n'
  set +e
  LOG_TMP_DIR="$(mktemp -d)"
  LOG_PIPE="$LOG_TMP_DIR/run.pipe"
  mkfifo "$LOG_PIPE"
  "${CMD[@]}" >"$LOG_PIPE" 2>&1 &
  CMD_PID=$!
  TIMER_PID=""

  # .estop watch
  # read -t 0.2 의 timeout(status>128)일 때 ESTOP_FILE 을 한 번씩 폴링한다.
  # 발견 시 on_exit 의 final_park (자동 rest 이동)을 건너뛰도록 FINAL_PARK_DONE
  # 을 kill 직전에 set 한 뒤 CMD_PID 를 종료한다 (kill 후 set 하면 EXIT trap 과 race).
  # SIGTERM 후 record_with_safety.py 가 모터 토크를 어떻게 풀어내는지는 본 shell
  # 밖 코드라 실 Jetson 테스트로 검증 필요.
  estop_seen=false
  while true; do
    if IFS= read -r -t 0.2 line; then
      printf '%s\n' "$line"
      if [[ "$line" == *"Recording episode "* ]]; then
        echo
        echo "==================================="
        echo "=== Policy 추론 시작 ==="
        echo "==================================="
        echo
        if [[ -z "$TIMER_PID" ]]; then
          episode_timer &
          TIMER_PID=$!
        fi
      fi
      continue
    fi

    read_status=$?

    if [[ -f "$ESTOP_FILE" ]]; then
      echo
      echo "[estop] E-STOP 파일 감지: $ESTOP_FILE"
      echo "[estop] final_park 를 건너뛰고 정책 프로세스를 즉시 종료합니다."
      FINAL_PARK_DONE=true
      estop_seen=true
      if [[ -n "$CMD_PID" ]] && kill -0 "$CMD_PID" 2>/dev/null; then
        kill "$CMD_PID" 2>/dev/null || true
      fi
      break
    fi

    # read -t timeout (status > 128) -> 다음 폴링으로
    if (( read_status > 128 )); then
      continue
    fi

    # EOF / pipe close -> 정상 루프 종료
    break
  done <"$LOG_PIPE"

  wait "$CMD_PID"
  wait_status=$?
  CMD_PID=""
  stop_timer
  cleanup_logs
  set -e

  if [[ "$estop_seen" == "true" ]]; then
    echo "[log] full log: $RUN_LOG_FILE"
    exit 3
  fi

  cmd_status=$wait_status
  if [[ $cmd_status -ne 0 ]]; then
    echo "[warn] policy 실행 종료 코드 != 0, 루프 중단"
    echo "[log] full log: $RUN_LOG_FILE"
    break
  fi

  if [[ $i -lt $NUM_EPISODES && "$AUTO_REST_MOVES" == "true" ]]; then
    echo "--- prep (next episode) ---"
    goto_rest prep
    echo "[prep] 다음 episode 준비 완료"
  fi
done

if [[ "$AUTO_REST_MOVES" == "true" ]]; then
  echo "[info] AUTO_REST_MOVES=true 이므로 종료 시 final park 가 실행됩니다."
else
  echo "[safe] AUTO_REST_MOVES=false 이므로 종료 시 final park 를 실행하지 않습니다."
fi
echo "[log] full log: $RUN_LOG_FILE"
