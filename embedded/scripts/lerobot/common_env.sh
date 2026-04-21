#!/usr/bin/env bash

normalize_side_input() {
  local raw="${1:-}"
  case "$raw" in
    left|LEFT|l|L) printf 'left' ;;
    right|RIGHT|r|R) printf 'right' ;;
    *) return 1 ;;
  esac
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
