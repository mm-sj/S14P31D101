#!/usr/bin/env bash
# S14P31D101-366 — 양팔 (bimanual) policy eval entry.
#
# - 32_run_policy.sh 와 28_record_bimanual_task_session.sh 의 합성:
#   * 32 의 eval 흐름 (profile resolve, policy preflight, episode loop, E-STOP, on_exit)
#   * 28 의 bimanual robot config (bi_so_follower + left/right_arm_config) 와 양팔 rest
# - robot.type=bi_so_follower 만 사용. teleop 은 eval 에 불필요 (policy 가 follower 직접 제어).
# - state/action dim=12, feature key: observation.images.left_front / .left_wrist / .right_wrist
#   (학습 모델의 input_features 와 일치해야 함 — 28 record 와 동일 패턴)
#
# 카메라 구성 (28 와 동일):
#   left_arm_config.cameras  = { front: RealSense, wrist: wrist_left V4L2 }
#   right_arm_config.cameras = { wrist: wrist_right V4L2 }
#
# 단일팔 eval 은 32/33 사용. 이 스크립트는 ARM_SIDE=both 전용.

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ROBOT_ENV="$ROOT_DIR/config/lerobot/robot.env"
TELEOP_ENV="${TELEOP_ENV:-$ROOT_DIR/config/lerobot/teleop.env}"
EVAL_ENV="${EVAL_ENV:-}"
DEFAULT_CALIBRATION_DIR="$ROOT_DIR/calibration/lerobot/shared"

cd "$ROOT_DIR"

VENV_DIR="$ROOT_DIR/.venv"
PYTHON_BIN="$VENV_DIR/bin/python"
if [[ ! -x "$PYTHON_BIN" ]]; then
  echo "[warn] repo venv python not found: $PYTHON_BIN" >&2
  echo "[warn] falling back to PATH python; run ./scripts/bootstrap.sh to recreate .venv." >&2
  PYTHON_BIN="$(command -v python3 || command -v python || true)"
else
  export VIRTUAL_ENV="$VENV_DIR"
  export PATH="$VENV_DIR/bin:$PATH"
fi

# === Profile selection helpers (32 mirror, bimanual default 만 다름) ===
list_eval_profiles() {
  local f
  for f in "$ROOT_DIR/config/lerobot"/eval*bimanual*.env; do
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
    echo "[error] config/lerobot/ 에 eval*bimanual*.env 파일이 없습니다." >&2
    return 2
  fi

  echo "사용 가능한 bimanual policy profile:" >&2
  local i name desc
  for ((i=0; i<${#profiles[@]}; i++)); do
    name="$(basename "${profiles[$i]}")"
    desc="$(profile_description "${profiles[$i]}")"
    if [[ -n "$desc" ]]; then
      printf '  %d) %-50s  %s\n' "$((i+1))" "$name" "$desc" >&2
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
  bimanual eval 설정 파일의 단축명 또는 경로.
  단축명은 config/lerobot/eval_<PROFILE>.env 로 매핑됩니다.
  예) kboard_create_bimanual_o1_masked_act_b96_ep30_cs80_as40_lr75e6

옵션:
  -l, --list   사용 가능한 bimanual profile 목록 출력 후 종료
  -h, --help   이 도움말 출력 후 종료

이 스크립트는 ARM_SIDE=both 전용. 단일팔 eval 은 32_run_policy.sh 사용.
EOF
}

# === Argument parsing ===
PROFILE_ARG=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    -l|--list) list_eval_profiles; exit 0 ;;
    -h|--help) print_usage; exit 0 ;;
    --) shift; break ;;
    -*) echo "[error] 알 수 없는 옵션: $1" >&2; print_usage >&2; exit 2 ;;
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
    echo "[error] EVAL_ENV 미지정 + TTY 아님. PROFILE 인자 또는 EVAL_ENV 환경변수 필요." >&2
    exit 2
  fi
fi
export EVAL_ENV
echo "[eval] EVAL_ENV=$EVAL_ENV"

if [[ -z "$PYTHON_BIN" || ! -x "$PYTHON_BIN" ]]; then
  echo "python interpreter not found."
  echo "먼저 ./scripts/bootstrap.sh 를 실행해 .venv 를 생성하세요."
  exit 1
fi
if [[ ! -f "$ROBOT_ENV" ]]; then
  echo "robot 설정 파일이 없습니다: $ROBOT_ENV"
  exit 1
fi
if [[ ! -f "$TELEOP_ENV" ]]; then
  echo "teleop 설정 파일이 없습니다: $TELEOP_ENV"
  echo "  ARM_LEFT/RIGHT_TELEOP_PORT/ID 가 teleop.env 에 있어야 합니다 (rest 단계용)."
  exit 1
fi
if [[ ! -f "$EVAL_ENV" ]]; then
  echo "eval 설정 파일이 없습니다: $EVAL_ENV"
  exit 1
fi

# === E-STOP ===
ESTOP_FILE="$ROOT_DIR/../.estop"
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
check_estop_or_exit "entry" 2

# === returncode (32 와 동일) ===
# 0 정상 / 1 정책 실패 / 2 사전검증 / 3 E-STOP / 130 SIGINT

COMMAND_OVERRIDE_NAMES=(
  POLICY_REPO_ID POLICY_TYPE
  EVAL_DATASET_REPO_ID EVAL_DATASET_ROOT EVAL_DATASET_PREFIX
  SINGLE_TASK NUM_EPISODES FPS EPISODE_TIME_S RESET_TIME_S
  PUSH_EVAL_TO_HUB
  AUTO_REST_MOVES REST_MAX_START_DELTA_DEG REST_MAX_FOLLOWING_ERROR_DEG
  EVAL_FRONT_SERIAL EVAL_FRONT_WIDTH EVAL_FRONT_HEIGHT EVAL_FRONT_FPS EVAL_FRONT_WARMUP_S EVAL_FRONT_USE_DEPTH
  EVAL_WRIST_LEFT_DEVICE EVAL_WRIST_LEFT_WIDTH EVAL_WRIST_LEFT_HEIGHT EVAL_WRIST_LEFT_FPS EVAL_WRIST_LEFT_WARMUP_S EVAL_WRIST_LEFT_FOURCC EVAL_WRIST_LEFT_BACKEND
  EVAL_WRIST_RIGHT_DEVICE EVAL_WRIST_RIGHT_WIDTH EVAL_WRIST_RIGHT_HEIGHT EVAL_WRIST_RIGHT_FPS EVAL_WRIST_RIGHT_WARMUP_S EVAL_WRIST_RIGHT_FOURCC EVAL_WRIST_RIGHT_BACKEND
  EVAL_ASSUME_YES
  EVAL_LOG_DIR EVAL_DEBUG_TIMING EVAL_DEBUG_ACTIONS EVAL_ACTION_LOG_EVERY EVAL_ACTION_LOG_SNAPSHOT_EVERY
  MAX_RELATIVE_TARGET
  BIMANUAL_FOLLOWER_ID
)
declare -A COMMAND_OVERRIDES=()
for name in "${COMMAND_OVERRIDE_NAMES[@]}"; do
  if [[ -v "$name" ]]; then
    COMMAND_OVERRIDES["$name"]="${!name}"
  fi
done

# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/lib/host_local_env.sh"

set -a
# shellcheck disable=SC1090
source "$ROBOT_ENV"
# shellcheck disable=SC1090
source "$TELEOP_ENV"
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

# === bimanual 강제 검증 ===
case "${ARM_SIDE:-}" in
  both|BOTH|bimanual|BIMANUAL|all|ALL) ;;
  *)
    echo "[error] $(basename "$0") 는 bimanual 전용입니다. EVAL_ENV 의 ARM_SIDE=both 가 필요합니다." >&2
    echo "        현재 ARM_SIDE='${ARM_SIDE:-}'." >&2
    echo "        단일팔 eval 은 32_run_policy.sh / 33_run_policy_smooth.sh 사용." >&2
    exit 2
    ;;
esac
ARM_SIDE=both
export ARM_SIDE
BIMANUAL_FOLLOWER_ID="${BIMANUAL_FOLLOWER_ID:-bimanual_follower}"
MAX_RELATIVE_TARGET="${MAX_RELATIVE_TARGET:-10}"
CALIBRATION_DIR="${HF_LEROBOT_CALIBRATION:-$DEFAULT_CALIBRATION_DIR}"
export HF_LEROBOT_CALIBRATION="$CALIBRATION_DIR"

# === bimanual preflight (28 일부 차용 — eval 은 teleop 미사용, 단 rest 단계는 leader 필요) ===
check_bimanual_eval_preflight() {
  : "${ARM_LEFT_ROBOT_PORT:?ARM_LEFT_ROBOT_PORT (robot.env)}"
  : "${ARM_RIGHT_ROBOT_PORT:?ARM_RIGHT_ROBOT_PORT (robot.env)}"

  # rest 단계용 leader (AUTO_REST_MOVES=true 일 때만 필요)
  if [[ "${AUTO_REST_MOVES:-false}" == "true" ]]; then
    : "${ARM_LEFT_TELEOP_PORT:?ARM_LEFT_TELEOP_PORT (teleop.env, AUTO_REST_MOVES=true)}"
    : "${ARM_RIGHT_TELEOP_PORT:?ARM_RIGHT_TELEOP_PORT (teleop.env, AUTO_REST_MOVES=true)}"
    : "${ARM_LEFT_ROBOT_ID:?ARM_LEFT_ROBOT_ID (robot.env)}"
    : "${ARM_RIGHT_ROBOT_ID:?ARM_RIGHT_ROBOT_ID (robot.env)}"
    : "${ARM_LEFT_TELEOP_ID:?ARM_LEFT_TELEOP_ID (teleop.env)}"
    : "${ARM_RIGHT_TELEOP_ID:?ARM_RIGHT_TELEOP_ID (teleop.env)}"
  fi

  # 모든 활성 포트 중복/존재 검증
  local -a ports=("$ARM_LEFT_ROBOT_PORT" "$ARM_RIGHT_ROBOT_PORT")
  if [[ "${AUTO_REST_MOVES:-false}" == "true" ]]; then
    ports+=("$ARM_LEFT_TELEOP_PORT" "$ARM_RIGHT_TELEOP_PORT")
  fi
  local seen=""
  for p in "${ports[@]}"; do
    if [[ "$seen" == *"|$p|"* ]]; then
      echo "[error] 양팔 포트가 중복됐습니다: $p" >&2
      return 2
    fi
    seen="${seen}|$p|"
    if [[ ! -e "$p" ]]; then
      echo "[error] 포트 device 가 존재하지 않습니다: $p" >&2
      return 2
    fi
  done

  # Calibration (BIMANUAL_FOLLOWER_ID_{left,right}.json)
  local cal_sub
  for cal_sub in \
    "robots/so_follower/${BIMANUAL_FOLLOWER_ID}_left.json" \
    "robots/so_follower/${BIMANUAL_FOLLOWER_ID}_right.json"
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

  return 0
}

# === RealSense serial resolver (32 fast path 동일) ===
resolve_realsense_serial() {
  local serial="${1:-auto}"
  if [[ -z "$serial" ]]; then serial="auto"; fi
  if [[ "$serial" != "auto" ]]; then
    printf '%s' "$serial"
    return 0
  fi
  local out_f err_f rc
  out_f="$(mktemp)"; err_f="$(mktemp)"
  "$PYTHON_BIN" - >"$out_f" 2>"$err_f" <<'PY'
import sys
try:
    import pyrealsense2 as rs
except Exception as exc:
    print(f"[error] pyrealsense2 import 실패: {exc!r}", file=sys.stderr)
    raise SystemExit(11)
ctx = rs.context()
serials = [dev.get_info(rs.camera_info.serial_number) for dev in ctx.devices]
if len(serials) == 0:
    print("[error] RealSense 미검출.", file=sys.stderr); raise SystemExit(12)
if len(serials) > 1:
    print(f"[error] RealSense 여러 대 연결됨: {serials}.", file=sys.stderr); raise SystemExit(13)
print(serials[0])
PY
  rc=$?
  if [[ $rc -eq 0 ]]; then
    cat "$out_f"; rm -f "$out_f" "$err_f"; return 0
  fi
  cat "$err_f" >&2
  rm -f "$out_f" "$err_f"
  return "$rc"
}

# === 양팔 카메라 JSON 빌더 (28 패턴, EVAL_* 변수 사용) ===
# left_arm: front (RealSense) + wrist (V4L2 wrist_left)
# right_arm: wrist (V4L2 wrist_right)
build_left_arm_eval_cameras_json() {
  local front_serial="$1"
  local wrist_dev="${EVAL_WRIST_LEFT_DEVICE:-${HOST_WRIST_LEFT_DEVICE:-}}"
  if [[ -z "$wrist_dev" || "$wrist_dev" == *"REPLACE_WITH"* ]]; then
    echo "[error] EVAL_WRIST_LEFT_DEVICE (또는 HOST_WRIST_LEFT_DEVICE) 가 비어있거나 placeholder." >&2
    return 2
  fi
  printf '{ front: {type: intelrealsense, serial_number_or_name: "%s", width: %s, height: %s, fps: %s, warmup_s: %s, use_depth: %s}, wrist: {type: opencv, index_or_path: "%s", width: %s, height: %s, fps: %s, warmup_s: %s, fourcc: "%s", backend: %s} }' \
    "$front_serial" \
    "${EVAL_FRONT_WIDTH:-640}" "${EVAL_FRONT_HEIGHT:-480}" "${EVAL_FRONT_FPS:-30}" "${EVAL_FRONT_WARMUP_S:-3}" "${EVAL_FRONT_USE_DEPTH:-false}" \
    "$wrist_dev" \
    "${EVAL_WRIST_LEFT_WIDTH:-640}" "${EVAL_WRIST_LEFT_HEIGHT:-480}" "${EVAL_WRIST_LEFT_FPS:-30}" "${EVAL_WRIST_LEFT_WARMUP_S:-1}" "${EVAL_WRIST_LEFT_FOURCC:-MJPG}" "${EVAL_WRIST_LEFT_BACKEND:-200}"
}

build_right_arm_eval_cameras_json() {
  local wrist_dev="${EVAL_WRIST_RIGHT_DEVICE:-${HOST_WRIST_RIGHT_DEVICE:-}}"
  if [[ -z "$wrist_dev" || "$wrist_dev" == *"REPLACE_WITH"* ]]; then
    echo "[error] EVAL_WRIST_RIGHT_DEVICE (또는 HOST_WRIST_RIGHT_DEVICE) 가 비어있거나 placeholder." >&2
    return 2
  fi
  printf '{ wrist: {type: opencv, index_or_path: "%s", width: %s, height: %s, fps: %s, warmup_s: %s, fourcc: "%s", backend: %s} }' \
    "$wrist_dev" \
    "${EVAL_WRIST_RIGHT_WIDTH:-640}" "${EVAL_WRIST_RIGHT_HEIGHT:-480}" "${EVAL_WRIST_RIGHT_FPS:-30}" "${EVAL_WRIST_RIGHT_WARMUP_S:-1}" "${EVAL_WRIST_RIGHT_FOURCC:-MJPG}" "${EVAL_WRIST_RIGHT_BACKEND:-200}"
}

# === Eval dataset name 생성 (32 mirror) ===
generate_eval_dataset_repo_id() {
  if [[ -n "${EVAL_DATASET_REPO_ID:-}" ]]; then return 0; fi
  if [[ -z "${EVAL_DATASET_PREFIX:-}" ]]; then
    echo "[error] EVAL_DATASET_REPO_ID 가 비어 있고 EVAL_DATASET_PREFIX 도 없습니다." >&2
    exit 2
  fi
  EVAL_DATASET_REPO_ID="${EVAL_DATASET_PREFIX%_}_$(date +%Y%m%d_%H%M%S)"
  export EVAL_DATASET_REPO_ID
  echo "[eval] generated EVAL_DATASET_REPO_ID=${EVAL_DATASET_REPO_ID}"
}
generate_eval_dataset_repo_id
eval_dataset_name="${EVAL_DATASET_REPO_ID##*/}"
if [[ "$eval_dataset_name" != eval_* ]]; then
  echo "[error] policy 실행 결과 dataset 이름은 eval_ 로 시작해야 합니다: ${EVAL_DATASET_REPO_ID}" >&2
  exit 2
fi
AUTO_REST_MOVES="${AUTO_REST_MOVES:-false}"

# === Required vars (eval) ===
: "${POLICY_REPO_ID:?POLICY_REPO_ID is required}"
: "${EVAL_DATASET_REPO_ID:?EVAL_DATASET_REPO_ID is required}"
: "${SINGLE_TASK:?SINGLE_TASK is required}"
: "${NUM_EPISODES:?NUM_EPISODES is required}"
: "${FPS:?FPS is required}"
: "${EPISODE_TIME_S:?EPISODE_TIME_S is required}"
: "${RESET_TIME_S:?RESET_TIME_S is required}"

# === 안전 확인 ===
if [[ "${EVAL_ASSUME_YES:-false}" != "true" ]]; then
  echo "================================================================"
  echo " [danger] 학습된 policy 가 bi_so_follower (양팔) 를 직접 제어합니다."
  echo
  echo "   policy        : ${POLICY_REPO_ID}"
  echo "   robot         : bi_so_follower (left+right)"
  echo "   left port     : ${ARM_LEFT_ROBOT_PORT}"
  echo "   right port    : ${ARM_RIGHT_ROBOT_PORT}"
  echo "   eval dataset  : ${EVAL_DATASET_REPO_ID}"
  echo "   episodes      : ${NUM_EPISODES} x ${EPISODE_TIME_S}s"
  echo
  echo " 양팔이 모두 움직입니다. 작업 영역 / 조명 / 물체 위치를 확인하세요."
  echo " 비정상 동작이 보이면 즉시 Ctrl+C 로 중단하세요."
  echo "================================================================"
  read -r -p "계속하려면 RUN 을 입력하세요: " confirm
  if [[ "$confirm" != "RUN" ]]; then
    echo "[abort] policy 추론을 취소했습니다."
    exit 130
  fi
fi

# === rest pose 양쪽 검증 ===
if [[ "$AUTO_REST_MOVES" == "true" ]]; then
  for side in left right; do
    leader_pose="$ROOT_DIR/config/lerobot/leader_${side}_rest_pose.json"
    follower_pose="$ROOT_DIR/config/lerobot/follower_${side}_rest_pose.json"
    if [[ ! -f "$leader_pose" || ! -f "$follower_pose" ]]; then
      echo "[error] ${side} rest pose 누락:" >&2
      echo "  leader  : $leader_pose" >&2
      echo "  follower: $follower_pose" >&2
      exit 1
    fi
  done
fi

# === bimanual rest (28 mirror — receiver right → source left) ===
goto_rest_one_side() {
  local side="$1" mode="$2"
  local leader_pose="$ROOT_DIR/config/lerobot/leader_${side}_rest_pose.json"
  local follower_pose="$ROOT_DIR/config/lerobot/follower_${side}_rest_pose.json"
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
    *) echo "[rest][error] 알 수 없는 side: $side" >&2; return 2 ;;
  esac
  echo "[rest] $side mode=$mode (robot=$robot_id, teleop=$teleop_id)"
  ROBOT_PORT="$robot_port" ROBOT_ID="$robot_id" \
  TELEOP_PORT="$teleop_port" TELEOP_ID="$teleop_id" \
    "$PYTHON_BIN" scripts/lerobot/calibration/internal/goto_rest.py \
      --mode="$mode" \
      --leader-rest-pose "$leader_pose" \
      --follower-rest-pose "$follower_pose"
}

goto_rest_bimanual() {
  local mode="$1"
  goto_rest_one_side right "$mode" || return $?
  goto_rest_one_side left "$mode" || return $?
}

# === Policy preflight (32 mirror) ===
print_policy_preflight() {
  "$PYTHON_BIN" - "$POLICY_REPO_ID" <<'PY'
from __future__ import annotations
import json, sys
from pathlib import Path
from huggingface_hub import snapshot_download

policy_path = sys.argv[1]
print(f"[policy] repo: {policy_path}")
cache_path = None
try:
    cache_path = Path(snapshot_download(repo_id=policy_path, repo_type="model", local_files_only=True))
    print(f"[policy] cache: {cache_path}")
except Exception as exc:
    print(f"[policy][warn] local cache lookup failed: {type(exc).__name__}: {exc}")
try:
    config_path = cache_path / "config.json" if cache_path is not None else None
    if config_path is None or not config_path.exists():
        raise FileNotFoundError("config.json not found")
    cfg = json.loads(config_path.read_text())
except Exception as exc:
    print(f"[policy][warn] raw config read failed: {type(exc).__name__}: {exc}")
    raise SystemExit(0)
print(f"[policy] type: {cfg.get('type')}  device: {cfg.get('device')}")
for attr in ("chunk_size", "n_action_steps", "n_obs_steps", "temporal_ensemble_coeff"):
    if attr in cfg:
        print(f"[policy] {attr}: {cfg.get(attr)}")
if cfg.get("input_features"):
    print("[policy] input_features:")
    for k, v in cfg["input_features"].items():
        print(f"  - {k}: {v}")
if cfg.get("output_features"):
    print("[policy] output_features:")
    for k, v in cfg["output_features"].items():
        print(f"  - {k}: {v}")
PY
}

: "${EPISODE_REMINDER_INTERVAL_S:=5}"
: "${EPISODE_WARN_AFTER_S:=20}"

CMD_PID=""
TIMER_PID=""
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

abort_now() {
  echo
  echo "[abort] Ctrl+C 감지. 즉시 종료합니다."
  FINAL_PARK_DONE=true
  stop_timer
  if [[ -n "$CMD_PID" ]] && kill -0 "$CMD_PID" 2>/dev/null; then
    kill -- -"$CMD_PID" 2>/dev/null || kill "$CMD_PID" 2>/dev/null || true
    wait "$CMD_PID" 2>/dev/null || true
  fi
  CMD_PID=""
  exit 130
}

FINAL_PARK_ARMED=false
final_park() {
  [[ "$FINAL_PARK_ARMED" != "true" ]] && return
  [[ "$FINAL_PARK_DONE" == "true" ]] && return
  FINAL_PARK_DONE=true
  echo
  echo "=== Final park (bimanual) ==="
  goto_rest_bimanual park || echo "[warn] final park 실패 (무시하고 종료)"
}
on_exit() { final_park; }
trap on_exit EXIT
trap abort_now INT TERM

# === Preflight ===
echo
echo "=== Bimanual preflight ==="
check_bimanual_eval_preflight

# === RealSense serial 결정 + cameras JSON ===
echo
echo "=== Camera preflight ==="
FRONT_SERIAL="$(resolve_realsense_serial "${EVAL_FRONT_SERIAL:-auto}")"
if [[ -z "$FRONT_SERIAL" ]]; then
  echo "[error] RealSense serial 검출 실패." >&2
  exit 2
fi
echo "[camera] front serial=$FRONT_SERIAL"
LEFT_CAMS_JSON="$(build_left_arm_eval_cameras_json "$FRONT_SERIAL")" || exit $?
RIGHT_CAMS_JSON="$(build_right_arm_eval_cameras_json)" || exit $?

# === Run logging ===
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
export PYTHONUNBUFFERED="${PYTHONUNBUFFERED:-1}"

{
  echo "# bimanual policy eval log"
  echo "timestamp=$(date -Is)"
  echo "eval_env=$EVAL_ENV"
  echo "policy_repo_id=$POLICY_REPO_ID"
  echo "robot_type=bi_so_follower"
  echo "bimanual_follower_id=$BIMANUAL_FOLLOWER_ID"
  echo "left_port=$ARM_LEFT_ROBOT_PORT  right_port=$ARM_RIGHT_ROBOT_PORT"
  echo "eval_dataset_repo_id=$EVAL_DATASET_REPO_ID"
  echo "fps=$FPS  episode_time_s=$EPISODE_TIME_S"
  echo "debug_timing=$LEROBOT_RECORD_TIMING  debug_actions=$LEROBOT_ACTION_LOG"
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

check_estop_or_exit "initial prep"
echo
echo "=== Initial prep ==="
if [[ "$AUTO_REST_MOVES" == "true" ]]; then
  goto_rest_bimanual prep
  FINAL_PARK_ARMED=true
  echo "[prep] 양팔 rest 이동 완료. 첫 episode 시작 가능합니다."
else
  echo "[safe] AUTO_REST_MOVES=false — 초기 prep 이동 건너뜀. 양팔 자세를 수동으로 맞춘 뒤 시작하세요."
fi

# === BASE_CMD (bi_so_follower + policy, 28 의 robot config 패턴) ===
EMBEDDED_RECORD_RUNTIME="${EMBEDDED_RECORD_RUNTIME:-record_with_safety}"
BASE_CMD=(
  "$PYTHON_BIN"
  "scripts/lerobot/runtime/${EMBEDDED_RECORD_RUNTIME}.py"
  "--robot.type=bi_so_follower"
  "--robot.id=${BIMANUAL_FOLLOWER_ID}"
  "--robot.left_arm_config.port=${ARM_LEFT_ROBOT_PORT}"
  "--robot.right_arm_config.port=${ARM_RIGHT_ROBOT_PORT}"
  "--robot.left_arm_config.use_degrees=true"
  "--robot.right_arm_config.use_degrees=true"
  "--robot.left_arm_config.max_relative_target=${MAX_RELATIVE_TARGET}"
  "--robot.right_arm_config.max_relative_target=${MAX_RELATIVE_TARGET}"
  "--robot.left_arm_config.cameras=${LEFT_CAMS_JSON}"
  "--robot.right_arm_config.cameras=${RIGHT_CAMS_JSON}"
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
if [[ -n "${EVAL_DATASET_ROOT:-}" ]]; then
  BASE_CMD+=("--dataset.root=${EVAL_DATASET_ROOT}")
fi
if [[ -n "${DISPLAY_DATA:-}" ]]; then
  BASE_CMD+=("--display_data=${DISPLAY_DATA}")
fi

# === Episode loop (32 mirror) ===
for ((i=1; i<=NUM_EPISODES; i++)); do
  echo
  echo "==================================="
  echo " Policy episode ${i} / ${NUM_EPISODES}  (bimanual)"
  echo " policy: ${POLICY_REPO_ID}"
  echo "==================================="

  if [[ $i -gt 1 ]]; then
    RESUME_FLAG="--resume=true"
  else
    RESUME_FLAG="--resume=false"
  fi
  CMD=("${BASE_CMD[@]}" "$RESUME_FLAG")
  printf 'Running:'; printf ' %q' "${CMD[@]}"; printf '\n'
  set +e
  setsid -- "${CMD[@]}" <&0 &
  CMD_PID=$!
  TIMER_PID=""
  if (( EPISODE_REMINDER_INTERVAL_S > 0 )); then
    episode_timer &
    TIMER_PID=$!
  fi

  estop_seen=false
  while kill -0 "$CMD_PID" 2>/dev/null; do
    if [[ -f "$ESTOP_FILE" ]]; then
      echo
      echo "[estop] E-STOP 파일 감지: $ESTOP_FILE"
      FINAL_PARK_DONE=true
      estop_seen=true
      kill -- -"$CMD_PID" 2>/dev/null || kill "$CMD_PID" 2>/dev/null || true
      break
    fi
    sleep 0.2
  done

  wait "$CMD_PID" 2>/dev/null
  wait_status=$?
  if (( wait_status == 127 )); then wait_status=0; fi
  CMD_PID=""
  stop_timer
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
    goto_rest_bimanual prep
    echo "[prep] 다음 episode 준비 완료"
  fi
done

if [[ "$AUTO_REST_MOVES" == "true" ]]; then
  echo "[info] AUTO_REST_MOVES=true — 종료 시 final park 실행."
else
  echo "[safe] AUTO_REST_MOVES=false — final park 건너뜀."
fi
echo "[log] full log: $RUN_LOG_FILE"
