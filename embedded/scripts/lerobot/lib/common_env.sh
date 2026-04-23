#!/usr/bin/env bash

normalize_side_input() {
  local raw="${1:-}"
  case "$raw" in
    left|LEFT|l|L) printf 'left' ;;
    right|RIGHT|r|R) printf 'right' ;;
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
    left|right) printf '%s' "$raw" ;;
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

zmq_camera_keys() {
  local raw key
  raw="${ZMQ_CAMERA_KEYS:-}"
  if [[ -z "$raw" ]]; then
    printf 'front\nside\n'
    return 0
  fi

  read -r -a _ZMQ_CAMERA_KEYS <<< "$raw"
  for key in "${_ZMQ_CAMERA_KEYS[@]}"; do
    normalize_camera_key "$key"
    printf '\n'
  done
}

zmq_var_name() {
  local key
  key="$(normalize_camera_key "$1")"
  local suffix="$2"
  printf 'ZMQ_%s_%s' "${key^^}" "$suffix"
}

zmq_var() {
  local key
  key="$(normalize_camera_key "$1")"
  local suffix="$2"
  local direct_var

  direct_var="$(zmq_var_name "$key" "$suffix")"
  if [[ -n "${!direct_var:-}" ]]; then
    printf '%s' "${!direct_var}"
    return 0
  fi

  case "${key}:${suffix}" in
    front:KIND) printf '%s' "realsense" ;;
    front:CAMERA_NAME) printf '%s' "${REALSENSE_ZMQ_CAMERA_NAME:-front}" ;;
    front:PORT) printf '%s' "${REALSENSE_ZMQ_PORT:-5555}" ;;
    front:SERIAL) printf '%s' "${REALSENSE_SERIAL:-248622302354}" ;;
    front:WIDTH) printf '%s' "${REALSENSE_RELAY_WIDTH:-640}" ;;
    front:HEIGHT) printf '%s' "${REALSENSE_RELAY_HEIGHT:-480}" ;;
    front:FPS) printf '%s' "${REALSENSE_RELAY_FPS:-15}" ;;
    front:JPEG_QUALITY) printf '%s' "${REALSENSE_RELAY_JPEG_QUALITY:-80}" ;;
    front:PREVIEW) printf '%s' "true" ;;
    side:KIND) printf '%s' "opencv" ;;
    side:CAMERA_NAME) printf '%s' "${SIDE_ZMQ_CAMERA_NAME:-side}" ;;
    side:PORT) printf '%s' "${SIDE_ZMQ_PORT:-5556}" ;;
    side:DEVICE) printf '%s' "${SIDE_CAMERA_DEVICE:-/dev/video0}" ;;
    side:WIDTH) printf '%s' "${SIDE_RELAY_WIDTH:-640}" ;;
    side:HEIGHT) printf '%s' "${SIDE_RELAY_HEIGHT:-480}" ;;
    side:FPS) printf '%s' "${SIDE_RELAY_FPS:-30}" ;;
    side:JPEG_QUALITY) printf '%s' "${SIDE_RELAY_JPEG_QUALITY:-80}" ;;
    side:BACKEND) printf '%s' "${SIDE_RELAY_BACKEND:-200}" ;;
    side:FOURCC) printf '%s' "${SIDE_RELAY_FOURCC:-MJPG}" ;;
    side:PREVIEW) printf '%s' "true" ;;
    *:WIDTH) printf '%s' "640" ;;
    *:HEIGHT) printf '%s' "480" ;;
    *:FPS) printf '%s' "30" ;;
    *:JPEG_QUALITY) printf '%s' "80" ;;
    *:BACKEND) printf '%s' "200" ;;
    *:FOURCC) printf '%s' "MJPG" ;;
    *:PREVIEW) printf '%s' "true" ;;
    *) return 1 ;;
  esac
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
  [[ -n "$value" ]] && export ROBOT_TYPE="$value"

  value="$(side_var "$side" "TELEOP_TYPE" || true)"
  [[ -n "$value" ]] && export TELEOP_TYPE="$value"

  value="$(side_var "$side" "ROBOT_PORT" || true)"
  [[ -n "$value" ]] && export ROBOT_PORT="$value"

  value="$(side_var "$side" "TELEOP_PORT" || true)"
  [[ -n "$value" ]] && export TELEOP_PORT="$value"

  value="$(side_var "$side" "ROBOT_ID" || true)"
  [[ -n "$value" ]] && export ROBOT_ID="$value"

  value="$(side_var "$side" "TELEOP_ID" || true)"
  [[ -n "$value" ]] && export TELEOP_ID="$value"

  value="$(side_var "$side" "ROBOT_CAMERAS" || true)"
  if [[ -n "$value" ]]; then
    export ROBOT_CAMERAS="$value"
  elif [[ "$side" == "left" && -n "${ROBOT_CAMERAS:-}" ]]; then
    export ROBOT_CAMERAS="${ROBOT_CAMERAS}"
  fi
}
