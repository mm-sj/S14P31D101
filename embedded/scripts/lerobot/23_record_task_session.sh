#!/usr/bin/env bash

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

DATASET_REPO_ID_OVERRIDE="${DATASET_REPO_ID:-}"
SINGLE_TASK_OVERRIDE="${SINGLE_TASK:-}"
ARM_SIDE_OVERRIDE="${ARM_SIDE:-}"
NUM_EPISODES_OVERRIDE="${NUM_EPISODES:-}"
DATASET_ROOT_OVERRIDE="${DATASET_ROOT:-}"
RECORD_SESSION_MODE_OVERRIDE="${RECORD_SESSION_MODE:-}"
RESET_TIME_S_OVERRIDE="${RESET_TIME_S:-}"

# CLI/env로 들어온 값을 보존했다가 *.env source 후 다시 덮어씌웁니다.
# 우선순위: env > record.env > teleop.env > 스크립트 default
# teleop.env는 하드웨어 기본값, record.env는 record profile이므로 record.env가
# DISPLAY_DATA/ROBOT_CAMERAS 같은 record 운영값을 덮어쓸 수 있어야 합니다.
# host.local.env 를 teleop/record env 보다 먼저 적재 (source-time fallback 평가용).
# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/lib/host_local_env.sh"

# shellcheck disable=SC1090
set -a
if [[ -f "$TELEOP_ENV" ]]; then
  # shellcheck disable=SC1090
  source "$TELEOP_ENV"
fi
source "$RECORD_ENV"
set +a

# common_env.sh: camera_mode_for_arm_side, resolve_wrist_camera_sides 등 helper
# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/lib/common_env.sh"

[[ -n "$DATASET_REPO_ID_OVERRIDE" ]] && DATASET_REPO_ID="$DATASET_REPO_ID_OVERRIDE"
[[ -n "$SINGLE_TASK_OVERRIDE" ]] && SINGLE_TASK="$SINGLE_TASK_OVERRIDE"
[[ -n "$ARM_SIDE_OVERRIDE" ]] && ARM_SIDE="$ARM_SIDE_OVERRIDE"
[[ -n "$NUM_EPISODES_OVERRIDE" ]] && NUM_EPISODES="$NUM_EPISODES_OVERRIDE"
[[ -n "$DATASET_ROOT_OVERRIDE" ]] && DATASET_ROOT="$DATASET_ROOT_OVERRIDE"
[[ -n "$RECORD_SESSION_MODE_OVERRIDE" ]] && RECORD_SESSION_MODE="$RECORD_SESSION_MODE_OVERRIDE"
[[ -n "$RESET_TIME_S_OVERRIDE" ]] && RESET_TIME_S="$RESET_TIME_S_OVERRIDE"

prompt_default() {
  local prompt="$1"
  local default="$2"
  local value

  if [[ -n "$default" ]]; then
    read -r -p "${prompt} [${default}]: " value
    printf '%s\n' "${value:-$default}"
  else
    read -r -p "${prompt}: " value
    printf '%s\n' "$value"
  fi
}

prompt_choice() {
  local prompt="$1"
  local default="$2"
  shift 2
  local choices=("$@")
  local value choice idx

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
  local name="$1"
  local value="$2"
  if [[ -z "$value" ]]; then
    echo "[error] ${name} 값이 비어 있습니다."
    exit 2
  fi
}

default_zone_for_side() {
  case "$1" in
    left) printf '%s\n' "left_safe_zone" ;;
    right) printf '%s\n' "right_safe_zone" ;;
    *) printf '%s\n' "left_safe_zone" ;;
  esac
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

shell_quote() {
  printf '%q' "$1"
}

persist_record_defaults() {
  local file="$RECORD_ENV"
  local tmp key value quoted
local keys=(
    DATASET_REPO_ID
    SINGLE_TASK
    ARM_SIDE
    CAMERA_MODE
    SESSION_ZONE
    OBJECT_START_PATTERN
    NUM_EPISODES
    RECORD_SESSION_MODE
    RESET_TIME_S
  )

  tmp="${file}.$$"
  cp "$file" "$tmp"

  for key in "${keys[@]}"; do
    value="${!key:-}"
    quoted="$(shell_quote "$value")"
    if grep -qE "^[[:space:]]*${key}=" "$tmp"; then
      sed -i -E "s|^[[:space:]]*${key}=.*|${key}=${quoted}|" "$tmp"
    else
      printf '\n%s=%s\n' "$key" "$quoted" >> "$tmp"
    fi
  done

  mv "$tmp" "$file"
  echo "[session] record.env defaults updated: $file"
}

append_session_note() {
  local status="$1"
  local dataset_dir notes_file fallback_dir fallback_file status_label

  dataset_dir="$(resolve_dataset_dir)"
  fallback_dir="$ROOT_DIR/outputs/record_sessions"
  fallback_file="$fallback_dir/$(safe_filename "$DATASET_REPO_ID").md"

  if [[ -d "$dataset_dir" ]]; then
    notes_file="$dataset_dir/dataset_notes.md"
    if [[ -f "$fallback_file" ]]; then
      {
        printf '\n<!-- migrated fallback notes from %s -->\n' "$fallback_file"
        cat "$fallback_file"
      } >> "$notes_file"
      mv "$fallback_file" "${fallback_file}.migrated_$(date +%Y%m%d_%H%M%S)"
    fi
  else
    mkdir -p "$fallback_dir"
    notes_file="$fallback_file"
  fi

  if [[ "$status" -eq 0 ]]; then
    status_label="success"
  else
    status_label="failure(exit=${status})"
  fi

  mkdir -p "$(dirname "$notes_file")"
  {
    printf '\n## Session: %s\n\n' "$SESSION_NAME"
    printf -- '- date: %s\n' "$(date -Iseconds)"
    printf -- '- status: %s\n' "$status_label"
    printf -- '- dataset_repo_id: `%s`\n' "$DATASET_REPO_ID"
    printf -- '- task: `%s`\n' "$SINGLE_TASK"
    printf -- '- arm_side: `%s`\n' "$ARM_SIDE"
    printf -- '- zone: `%s`\n' "$SESSION_ZONE"
    printf -- '- object_start_pattern: `%s`\n' "$OBJECT_START_PATTERN"
    printf -- '- requested_episodes: %s\n' "$NUM_EPISODES"
    printf -- '- record_mode: `%s`\n' "${RECORD_SESSION_MODE:-loop}"
    printf -- '- reset_time_s: %s\n' "${RESET_TIME_S:-unknown}"
    printf -- '- auto_rest_moves: %s\n' "${AUTO_REST_MOVES:-unknown}"
    printf -- '- rest_max_following_error_deg: %s\n' "${REST_MAX_FOLLOWING_ERROR_DEG:-unknown}"
    printf -- '- aux_camera_arm_hold: %s\n' "${AUX_CAMERA_ARM_HOLD:-unknown}"
    printf -- '- resume: %s\n' "${RESUME:-false}"
    printf -- '- calibration_dir: `%s`\n' "${HF_LEROBOT_CALIBRATION:-$ROOT_DIR/calibration/lerobot/shared}"
    printf -- '- follower_rest_pose: `config/lerobot/follower_%s_rest_pose.json`\n' "$ARM_SIDE"
    printf -- '- leader_rest_pose: `config/lerobot/leader_%s_rest_pose.json`\n' "$ARM_SIDE"
    printf -- '- camera_keys: `%s`\n' "${EXPECTED_CAMERA_KEYS:-unknown}"
    printf -- '- demonstrator: `%s`\n' "${DEMONSTRATOR_ID:-gunho}"
    if [[ -n "${SESSION_NOTES:-}" ]]; then
      printf -- '- notes: %s\n' "$SESSION_NOTES"
    fi
  } >> "$notes_file"

  echo "[session] notes appended: $notes_file"
}

echo "==================================="
echo " LeRobot task record session"
echo "==================================="
echo
echo "고정값은 record.env에서 읽고, 이번 수집 세션 정보만 입력합니다."
echo "실패 episode는 저장하지 말고 record 중 폐기하세요."
echo "기본값은 direct record + Rerun DISPLAY_DATA preview입니다."
echo "record profile: $RECORD_ENV"
echo

DEFAULT_DATASET_REPO_ID="${SESSION_DATASET_REPO_ID:-${DATASET_REPO_ID:-}}"
if [[ -z "$DEFAULT_DATASET_REPO_ID" ]]; then
  DEFAULT_DATASET_REPO_ID="${DATASET_PREFIX:-ssafy-d101/desk_clear_buds_keys_left_direct}_$(date +%Y%m%d_%H%M%S)"
fi
DATASET_REPO_ID="$(prompt_default "dataset repo id" "$DEFAULT_DATASET_REPO_ID")"
require_value "dataset repo id" "$DATASET_REPO_ID"
if [[ "$DATASET_REPO_ID" != */* ]]; then
  echo "[error] dataset repo id 는 <author>/<name> 형식이어야 합니다 (HF Hub 호환)." >&2
  echo "        입력값: $DATASET_REPO_ID" >&2
  echo "        예: ssafy-d101/${DATASET_REPO_ID}" >&2
  exit 2
fi

# TODO: remove this pen->buds fallback after desk_clear_buds_left_v1 pilot/bulk
# collection has moved out of the old pen record.env default.
DEFAULT_TASK="${SESSION_TASK:-${SINGLE_TASK:-desk_clear_buds_left_pick_place}}"
if [[ "$DATASET_REPO_ID" == *"desk_clear_buds_left"* && "$DEFAULT_TASK" == "pick_and_place_pen" ]]; then
  DEFAULT_TASK="desk_clear_buds_left_pick_place"
fi
SINGLE_TASK="$(prompt_default "task label" "$DEFAULT_TASK")"
require_value "task label" "$SINGLE_TASK"

ARM_SIDE="$(prompt_choice "arm side" "${SESSION_ARM_SIDE:-${ARM_SIDE:-left}}" left right)"
case "$ARM_SIDE" in
  left|right) ;;
  *)
    echo "[error] record session은 한 번에 한 팔만 지원합니다: $ARM_SIDE"
    echo "        both는 state/action dim과 task 의미가 달라지는 별도 dataset으로 다뤄야 합니다."
    exit 2
    ;;
esac

# CAMERA_MODE 자동 파생: ARM_SIDE=right → front_wrist_right (dataset 키도 wrist_right)
# 사용자 record.env override 있으면 그 값을 존중 (auto 가 아닌 경우).
if [[ -z "${CAMERA_MODE:-}" || "${CAMERA_MODE,,}" == "auto" ]]; then
  CAMERA_MODE="$(camera_mode_for_arm_side "$ARM_SIDE")"
  echo "[session] CAMERA_MODE auto-derived: $CAMERA_MODE (ARM_SIDE=$ARM_SIDE)"
fi

if [[ "$ARM_SIDE" == "left" ]]; then
  SESSION_ZONE="$(prompt_choice "zone" "${SESSION_ZONE:-left_safe_zone}" left_safe_zone left_extended_zone left_box_zone custom)"
else
  SESSION_ZONE="$(prompt_choice "zone" "${SESSION_ZONE:-right_safe_zone}" right_safe_zone right_extended_zone right_box_zone custom)"
fi
if [[ "$SESSION_ZONE" == "custom" ]]; then
  SESSION_ZONE="$(prompt_default "custom zone name" "$(default_zone_for_side "$ARM_SIDE")")"
fi
require_value "zone" "$SESSION_ZONE"

NUM_EPISODES="$(prompt_choice "episode 수" "${SESSION_NUM_EPISODES:-5}" 5 10 15 20 50 custom)"
if [[ "$NUM_EPISODES" == "custom" ]]; then
  NUM_EPISODES="$(prompt_default "custom episode 수" "5")"
fi
if ! [[ "$NUM_EPISODES" =~ ^[0-9]+$ ]] || (( NUM_EPISODES < 1 )); then
  echo "[error] episode 수는 1 이상의 정수여야 합니다: $NUM_EPISODES"
  exit 2
fi

RECORD_SESSION_MODE="$(prompt_choice "record mode" "${RECORD_SESSION_MODE:-batch}" batch loop)"
case "$RECORD_SESSION_MODE" in
  loop|batch) ;;
  *)
    echo "[error] record mode는 loop 또는 batch여야 합니다: $RECORD_SESSION_MODE"
    exit 2
    ;;
esac

if [[ "$RECORD_SESSION_MODE" == "batch" ]]; then
  RESET_TIME_S="$(prompt_default "episode 사이 정비 시간(기록 안 함, 0~10초 정수, 예: 3/5/8)" "${RESET_TIME_S:-5}")"
else
  RESET_TIME_S="$(prompt_default "episode 사이 정비 시간(0~10초 정수, 예: 5/8/10)" "${RESET_TIME_S:-8}")"
fi
if ! [[ "$RESET_TIME_S" =~ ^[0-9]+$ ]] || (( RESET_TIME_S < 0 || RESET_TIME_S > 10 )); then
  echo "[error] RESET_TIME_S는 0~10 정수여야 합니다: $RESET_TIME_S"
  exit 2
fi

OBJECT_START_PATTERN="$(prompt_choice "object start pattern" "${OBJECT_START_PATTERN:-5_grid}" 5_grid safe_random extended_random mixed custom)"
if [[ "$OBJECT_START_PATTERN" == "custom" ]]; then
  OBJECT_START_PATTERN="$(prompt_default "custom object start pattern" "5_grid")"
fi

DEFAULT_SESSION_NAME="${SESSION_NAME:-}"
if [[ -z "$DEFAULT_SESSION_NAME" ]]; then
  DATASET_BASENAME="${DATASET_REPO_ID##*/}"
  case "$OBJECT_START_PATTERN" in
    5_grid) DEFAULT_SESSION_NAME="safe_pilot_${DATASET_BASENAME}_$(date +%Y%m%d_%H%M%S)" ;;
    *) DEFAULT_SESSION_NAME="${SESSION_ZONE}_${OBJECT_START_PATTERN}_$(date +%Y%m%d_%H%M%S)" ;;
  esac
fi
SESSION_NAME="$(prompt_default "session name" "$DEFAULT_SESSION_NAME")"

DEFAULT_NOTES="${SESSION_NOTES:-}"
if [[ -z "$DEFAULT_NOTES" && "$DATASET_REPO_ID" == *"desk_clear_buds_left"* ]]; then
  DEFAULT_NOTES="buds only, ${SESSION_ZONE} ${OBJECT_START_PATTERN}, fixed orientation, right arm rest_fixed_camera_aux"
fi
SESSION_NOTES="$(prompt_default "notes (optional)" "$DEFAULT_NOTES")"

DATASET_DIR="$(resolve_dataset_dir)"
DEFAULT_RESUME="false"
if [[ -d "$DATASET_DIR" ]]; then
  DEFAULT_RESUME="true"
fi
RESUME="$(prompt_choice "기존 dataset에 이어붙일까요?" "${RESUME:-$DEFAULT_RESUME}" false true)"
case "$RESUME" in
  true|false) ;;
  *)
    echo "[error] RESUME은 true 또는 false여야 합니다: $RESUME"
    exit 2
    ;;
esac

export DATASET_REPO_ID
export SINGLE_TASK
export ARM_SIDE
export SESSION_ZONE
export NUM_EPISODES
export OBJECT_START_PATTERN
export SESSION_NAME
export SESSION_NOTES
export RESUME
export RECORD_SESSION_MODE
export RESET_TIME_S
export AUTO_REST_MOVES
export REST_MAX_START_DELTA_DEG
export REST_MAX_FOLLOWING_ERROR_DEG
export AUX_CAMERA_ARM_ENABLE
export AUX_CAMERA_ARM_SIDE
export AUX_CAMERA_ARM_HOLD
export AUX_CAMERA_SETUP_WAIT_S
export AUX_CAMERA_PARK_DURATION_S
export RECORD_CAMERA_BACKEND
export DISPLAY_DATA
export CAMERA_MODE
export RECORD_FRONT_SERIAL
export RECORD_FRONT_WIDTH
export RECORD_FRONT_HEIGHT
export RECORD_FRONT_FPS
export RECORD_FRONT_WARMUP_S
export RECORD_FRONT_USE_DEPTH
export RECORD_WRIST_LEFT_DEVICE
export RECORD_WRIST_LEFT_WIDTH
export RECORD_WRIST_LEFT_HEIGHT
export RECORD_WRIST_LEFT_FPS
export RECORD_WRIST_LEFT_WARMUP_S
export RECORD_WRIST_LEFT_FOURCC
export RECORD_WRIST_LEFT_BACKEND
export RECORD_WRIST_RIGHT_DEVICE
export RECORD_WRIST_RIGHT_WIDTH
export RECORD_WRIST_RIGHT_HEIGHT
export RECORD_WRIST_RIGHT_FPS
export RECORD_WRIST_RIGHT_WARMUP_S
export RECORD_WRIST_RIGHT_FOURCC
export RECORD_WRIST_RIGHT_BACKEND

echo
echo "==================================="
echo " Session summary"
echo "==================================="
echo "dataset       : $DATASET_REPO_ID"
echo "task          : $SINGLE_TASK"
echo "arm_side      : $ARM_SIDE"
echo "zone          : $SESSION_ZONE"
echo "episodes      : $NUM_EPISODES"
echo "record mode   : $RECORD_SESSION_MODE"
echo "reset window  : ${RESET_TIME_S}s"
echo "aux camera arm: ${AUX_CAMERA_ARM_ENABLE:-false} (${AUX_CAMERA_ARM_SIDE:-opposite})"
echo "aux hold      : ${AUX_CAMERA_ARM_HOLD:-unknown}"
echo "rest safety   : follow_error<=${REST_MAX_FOLLOWING_ERROR_DEG:-unknown}deg"
echo "start pattern : $OBJECT_START_PATTERN"
echo "session name  : $SESSION_NAME"
echo "resume        : $RESUME"
echo "dataset dir   : $DATASET_DIR"
if [[ -n "$SESSION_NOTES" ]]; then
  echo "notes         : $SESSION_NOTES"
fi
echo
read -r -p "위 설정으로 record를 시작하려면 RUN 입력: " confirm
if [[ "${confirm^^}" != "RUN" ]]; then
  echo "[cancel] record를 시작하지 않았습니다."
  exit 0
fi

persist_record_defaults

set +e
"$ROOT_DIR/scripts/lerobot/20_record_pen.sh"
status=$?
set -e

append_session_note "$status"
exit "$status"
