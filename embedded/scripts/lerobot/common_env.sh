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

legacy_index_for_side() {
  local side="$1"
  case "$side" in
    left) printf '1' ;;
    right) printf '2' ;;
    *) return 1 ;;
  esac
}

arm_sides() {
  local raw side
  if [[ -n "${ARM_SIDES:-}" ]]; then
    read -r -a _ARM_SIDES <<< "${ARM_SIDES}"
    for side in "${_ARM_SIDES[@]}"; do
      normalize_side_strict "$side"
      printf '\n'
    done
    return 0
  fi

  if [[ -n "${ARM_COUNT:-}" ]]; then
    if [[ "${ARM_COUNT}" -ge 1 ]]; then
      printf 'left\n'
    fi
    if [[ "${ARM_COUNT}" -ge 2 ]]; then
      printf 'right\n'
    fi
    return 0
  fi

  return 1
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
  local direct_var legacy_var legacy_index

  direct_var="$(side_var_name "$side" "$suffix")"
  if [[ -n "${!direct_var:-}" ]]; then
    printf '%s' "${!direct_var}"
    return 0
  fi

  if legacy_index="$(legacy_index_for_side "$side" 2>/dev/null)"; then
    legacy_var="ARM_${legacy_index}_${suffix}"
    if [[ -n "${!legacy_var:-}" ]]; then
      printf '%s' "${!legacy_var}"
      return 0
    fi
  fi

  return 1
}
