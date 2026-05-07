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
