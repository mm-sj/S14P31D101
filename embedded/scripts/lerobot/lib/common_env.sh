#!/usr/bin/env bash

normalize_side_input() {
  local raw="${1:-}"
  case "$raw" in
    left|LEFT|l|L) printf 'left' ;;
    right|RIGHT|r|R) printf 'right' ;;
    both|BOTH|b|B|bimanual|BIMANUAL) printf 'both' ;;
    *) return 1 ;;
  esac
}

normalize_camera_key() {
  local raw="${1:-}"
  [[ -n "$raw" ]] || return 1
  printf '%s' "${raw,,}"
}

normalize_side_strict() {
  local raw="${1:-}"
  case "$raw" in
    left|right|both) printf '%s' "$raw" ;;
    *) return 1 ;;
  esac
}

arm_sides() {
  local raw side
  [[ -n "${ARM_SIDES:-}" ]] || return 1

  read -r -a _ARM_SIDES <<< "${ARM_SIDES}"
  for side in "${_ARM_SIDES[@]}"; do
    normalize_side_strict "$side"
    printf '\n'
  done
}

side_var_name() {
  local side
  side="$(normalize_side_strict "$1")"
  local suffix="$2"
  printf 'ARM_%s_%s' "${side^^}" "$suffix"
}

side_var() {
  local side
  side="$(normalize_side_strict "$1")"
  local suffix="$2"
  local direct_var

  direct_var="$(side_var_name "$side" "$suffix")"
  if [[ -n "${!direct_var:-}" ]]; then
    printf '%s' "${!direct_var}"
    return 0
  fi

  return 1
}

resolve_selected_side() {
  local requested="${1:-${ARM_SIDE:-}}"
  local -a sides=()

  if ! mapfile -t sides < <(arm_sides 2>/dev/null); then
    return 1
  fi

  if [[ -n "$requested" ]]; then
    normalize_side_input "$requested"
    return $?
  fi

  if [[ "${#sides[@]}" -eq 1 ]]; then
    printf '%s' "${sides[0]}"
    return 0
  fi

  return 1
}

export_side_runtime_env() {
  local side
  side="$(normalize_side_strict "$1")"

  local value=""

  value="$(side_var "$side" "ROBOT_TYPE" || true)"
  export ROBOT_TYPE="${value:-so101_follower}"

  value="$(side_var "$side" "TELEOP_TYPE" || true)"
  export TELEOP_TYPE="${value:-so101_leader}"

  value="$(side_var "$side" "ROBOT_PORT" || true)"
  [[ -n "$value" ]] && export ROBOT_PORT="$value"

  value="$(side_var "$side" "TELEOP_PORT" || true)"
  [[ -n "$value" ]] && export TELEOP_PORT="$value"

  value="$(side_var "$side" "ROBOT_ID" || true)"
  export ROBOT_ID="${value:-$side}"

  value="$(side_var "$side" "TELEOP_ID" || true)"
  export TELEOP_ID="${value:-leader_${side}}"

  value="$(side_var "$side" "ROBOT_CAMERAS" || true)"
  if [[ -n "$value" ]]; then
    export ROBOT_CAMERAS="$value"
  elif [[ -n "${ROBOT_CAMERAS:-}" ]]; then
    export ROBOT_CAMERAS="${ROBOT_CAMERAS}"
  fi
}

# RealSense 시리얼 동적 resolve. auto 면 한 대 연결된 장치의 시리얼을 자동 선택,
# 그 외 값은 그대로 통과. 32_run_policy.sh / 20_record_pen.sh 의 동명 helper 와 동일 동작.
#
# Exit code (S14P31D101-332):
#   0  : 정상, stdout 에 serial
#   11 : pyrealsense2 import 실패 → uv 환경/lock 손상
#   12 : RealSense 0 대 검출 → USB/udev/librealsense 미연결
#   13 : RealSense 여러 대 → serial 직접 지정 필요
#   기타 : uv run python 자체 실패 (lock 미일치 등)
resolve_realsense_serial() {
  local serial="${1:-auto}"
  if [[ -z "$serial" ]]; then
    serial="auto"
  fi
  if [[ "$serial" != "auto" ]]; then
    printf '%s' "$serial"
    return 0
  fi

  local out_f err_f rc
  out_f="$(mktemp)"
  err_f="$(mktemp)"
  uv run python - >"$out_f" 2>"$err_f" <<'PY'
import sys
try:
    import pyrealsense2 as rs
except Exception as exc:
    print(f"[error] pyrealsense2 import 실패: {exc!r}", file=sys.stderr)
    raise SystemExit(11)

ctx = rs.context()
serials = [dev.get_info(rs.camera_info.serial_number) for dev in ctx.devices]
if len(serials) == 0:
    print("[error] RealSense 미검출. USB 연결 / udev 규칙 / librealsense 설치를 확인하세요.", file=sys.stderr)
    raise SystemExit(12)
if len(serials) > 1:
    print(f"[error] RealSense 가 여러 대 연결됨: {serials}.", file=sys.stderr)
    raise SystemExit(13)
print(serials[0])
PY
  rc=$?
  if [[ $rc -eq 0 ]]; then
    cat "$out_f"
    rm -f "$out_f" "$err_f"
    return 0
  fi
  case $rc in
    11) cat "$err_f" >&2
        echo "        → \`uv sync\` 후 재시도하세요 (pyproject/uv.lock 정합성 확인)." >&2 ;;
    12) cat "$err_f" >&2
        echo "        → \`lsusb | grep -i intel\` 로 RealSense USB enumeration 확인, 또는 librealsense udev rules 설치 점검." >&2 ;;
    13) cat "$err_f" >&2
        echo "        → RECORD_FRONT_SERIAL=<serial> 또는 EVAL_FRONT_SERIAL=<serial> 으로 직접 지정 (host.local.env 또는 명령 앞에서 override 가능)." >&2 ;;
    *)  echo "[error] uv run python 자체 실패 (exit=$rc). \`uv sync\` 또는 \`uv lock --check\` 로 lock 정합성을 확인하세요." >&2
        if [[ -s "$err_f" ]]; then
          echo "        uv stderr ↓" >&2
          sed 's/^/          /' "$err_f" >&2
        fi ;;
  esac
  rm -f "$out_f" "$err_f"
  return "$rc"
}

# robot.env 의 EVAL_FRONT_*/EVAL_WRIST_*_DEVICE 변수로 lerobot direct camera dict
# 한 줄을 빌드해 stdout 으로 출력. AUX_CAMERA_ARM_ENABLE=false + CAMERA_MODE=front_wrist_left
# 일 때만 wrist_right 를 제외 (학습 시 카메라 구성과 일치).
# 32_run_policy.sh 의 build_direct_robot_cameras 와 동일 로직 — 향후 통합 대상.
build_robot_cameras_direct() {
  local front_serial rc
  front_serial="$(resolve_realsense_serial "${EVAL_FRONT_SERIAL:-auto}")"
  rc=$?
  if [[ $rc -ne 0 || -z "$front_serial" ]]; then
    return "${rc:-2}"
  fi

  : "${EVAL_WRIST_LEFT_DEVICE:?EVAL_WRIST_LEFT_DEVICE is required for direct camera backend}"

  local wrist_right_active=true
  if [[ "${AUX_CAMERA_ARM_ENABLE:-true}" == "false" && "${CAMERA_MODE:-}" == "front_wrist_left" ]]; then
    wrist_right_active=false
  fi

  if [[ "$wrist_right_active" == "true" ]]; then
    : "${EVAL_WRIST_RIGHT_DEVICE:?EVAL_WRIST_RIGHT_DEVICE is required for direct camera backend}"
  fi

  if [[ "$EVAL_WRIST_LEFT_DEVICE" == *"REPLACE_WITH"* ]]; then
    echo "[error] robot.env 의 wrist_left camera device placeholder 를 실제 /dev/v4l/by-path 값으로 바꾸세요." >&2
    echo "        EVAL_WRIST_LEFT_DEVICE=${EVAL_WRIST_LEFT_DEVICE}" >&2
    return 2
  fi
  if [[ "$wrist_right_active" == "true" && "$EVAL_WRIST_RIGHT_DEVICE" == *"REPLACE_WITH"* ]]; then
    echo "[error] robot.env 의 wrist_right camera device placeholder 를 실제 /dev/v4l/by-path 값으로 바꾸세요." >&2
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

  cameras_json+=" }"
  printf '%s' "$cameras_json"
}
