#!/usr/bin/env bash
# prompt_history.sh — 인터랙티브 prompt 입력값을 user-home 캐시에 영속화.
#
# 호출자 책임:
#   1. PROMPT_HISTORY_FILE 환경변수 설정 (예: ~/.cache/lerobot_prompt_history_23.env)
#   2. source 이 파일 후 prompt_history_init 호출
#   3. ask_text / ask_choice 호출
#
# 핵심 차이 (기존 prompt_default/prompt_choice 대비):
#   - history 에서 마지막 입력값을 default 로 우선 사용 (없으면 호출자 fallback)
#   - 검증 실패 시 exit 하지 않고 같은 prompt 재입력 (retry loop)
#   - 입력 즉시 history 에 저장 (RUN 입력까지 안 가도 다음 실행에 반영)

prompt_history_init() {
  local file="${PROMPT_HISTORY_FILE:-}"
  if [[ -z "$file" ]]; then
    echo "[prompt_history] PROMPT_HISTORY_FILE 이 설정되어 있지 않습니다." >&2
    return 2
  fi
  mkdir -p "$(dirname "$file")"
  if [[ -f "$file" ]]; then
    set -a
    # shellcheck disable=SC1090
    source "$file"
    set +a
  fi
}

prompt_history_get() {
  local key="$1" fallback="${2:-}"
  local var="HIST_${key}"
  local value="${!var:-}"
  if [[ -n "$value" ]]; then
    printf '%s' "$value"
  else
    printf '%s' "$fallback"
  fi
}

prompt_history_save() {
  local key="$1" value="$2"
  local file="${PROMPT_HISTORY_FILE:-}"
  [[ -n "$file" ]] || return 1

  local var="HIST_${key}"
  export "${var}=${value}"

  local quoted
  printf -v quoted '%q' "$value"

  local tmp
  tmp="$(mktemp)"
  if [[ -f "$file" ]]; then
    grep -v "^${var}=" "$file" > "$tmp" || true
  fi
  printf '%s=%s\n' "$var" "$quoted" >> "$tmp"
  mv "$tmp" "$file"
}

# ask_text KEY LABEL FALLBACK_DEFAULT [VALIDATOR_FN]
# - validator 함수는 stderr 에 에러 메시지 출력 후 non-zero 반환 → 같은 prompt 재시도.
# - validator 없으면 빈 문자열 거부.
ask_text() {
  local key="$1" label="$2" fallback="$3" validator="${4:-}"
  local default value
  while :; do
    default="$(prompt_history_get "$key" "$fallback")"
    if [[ -n "$default" ]]; then
      read -r -p "${label} [${default}]: " value
      value="${value:-$default}"
    else
      read -r -p "${label}: " value
    fi
    if [[ -n "$validator" ]]; then
      if ! "$validator" "$value"; then
        continue
      fi
    elif [[ -z "$value" ]]; then
      echo "[error] ${label} 값이 비어 있습니다. 다시 입력하세요." >&2
      continue
    fi
    prompt_history_save "$key" "$value"
    printf '%s' "$value"
    return 0
  done
}

# ask_choice KEY LABEL FALLBACK_DEFAULT CHOICE [CHOICE...]
# - 선택지에 없는 값/잘못된 번호 → 재입력.
ask_choice() {
  local key="$1" label="$2" fallback="$3"
  shift 3
  local choices=("$@")
  local default value matched c idx
  while :; do
    default="$(prompt_history_get "$key" "$fallback")"
    echo "$label" >&2
    idx=1
    for c in "${choices[@]}"; do
      if [[ "$c" == "$default" ]]; then
        echo "  ${idx}) ${c} (default)" >&2
      else
        echo "  ${idx}) ${c}" >&2
      fi
      idx=$((idx + 1))
    done
    read -r -p "선택 [${default}]: " value
    value="${value:-$default}"

    matched=""
    for c in "${choices[@]}"; do
      if [[ "$value" == "$c" ]]; then
        matched="$c"
        break
      fi
    done
    if [[ -z "$matched" && "$value" =~ ^[0-9]+$ ]] && (( value >= 1 && value <= ${#choices[@]} )); then
      matched="${choices[$((value - 1))]}"
    fi
    if [[ -z "$matched" ]]; then
      echo "[error] 잘못된 선택: $value (1~${#choices[@]} 또는 항목 이름)" >&2
      continue
    fi
    prompt_history_save "$key" "$matched"
    printf '%s' "$matched"
    return 0
  done
}

# Validators
validate_repo_id() {
  local v="$1"
  if [[ -z "$v" ]]; then
    echo "[error] dataset repo id 가 비어 있습니다." >&2
    return 1
  fi
  if [[ "$v" != */* ]]; then
    echo "[error] dataset repo id 는 <author>/<name> 형식이어야 합니다 (예: ssafy-d101/${v})." >&2
    return 1
  fi
  return 0
}

validate_positive_int() {
  local v="$1"
  if ! [[ "$v" =~ ^[0-9]+$ ]] || (( v < 1 )); then
    echo "[error] 1 이상의 정수여야 합니다: $v" >&2
    return 1
  fi
  return 0
}

validate_int_range_0_10() {
  local v="$1"
  if ! [[ "$v" =~ ^[0-9]+$ ]] || (( v < 0 || v > 10 )); then
    echo "[error] 0~10 정수여야 합니다: $v" >&2
    return 1
  fi
  return 0
}
