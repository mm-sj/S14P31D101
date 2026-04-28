#!/usr/bin/env bash

last_dataset_file() {
  printf '%s\n' "${LAST_DATASET_FILE:-$ROOT_DIR/outputs/.last_dataset}"
}

generate_dataset_repo_id_if_needed() {
  if [[ -n "${DATASET_REPO_ID:-}" ]]; then
    return 0
  fi

  if [[ -z "${DATASET_PREFIX:-}" ]]; then
    echo "[error] DATASET_REPO_ID 가 비어 있고 DATASET_PREFIX 도 없습니다."
    echo "  config/lerobot/record.env 에 DATASET_PREFIX 를 설정하거나,"
    echo "  DATASET_REPO_ID=team_em/<dataset_name> 으로 명시하세요."
    return 2
  fi

  local suffix
  suffix="$(date +%Y%m%d_%H%M%S)"
  DATASET_REPO_ID="${DATASET_PREFIX%_}_${suffix}"
  export DATASET_REPO_ID
  echo "[dataset] generated DATASET_REPO_ID=${DATASET_REPO_ID}"
}

write_last_dataset() {
  local file tmp
  file="$(last_dataset_file)"
  mkdir -p "$(dirname "$file")"
  tmp="${file}.$$"

  {
    printf 'DATASET_REPO_ID=%q\n' "${DATASET_REPO_ID:-}"
    printf 'DATASET_ROOT=%q\n' "${DATASET_ROOT:-}"
    printf 'ARM_SIDE=%q\n' "${SELECTED_SIDE:-${ARM_SIDE:-}}"
    printf 'RECORDED_AT=%q\n' "$(date -Iseconds)"
  } > "$tmp"

  mv "$tmp" "$file"
  echo "[dataset] last dataset pointer updated: $file"
}

load_last_dataset_if_needed() {
  if [[ -n "${DATASET_REPO_ID:-}" ]]; then
    return 0
  fi

  local file
  file="$(last_dataset_file)"
  if [[ ! -f "$file" ]]; then
    echo "[error] DATASET_REPO_ID 가 비어 있고 last dataset pointer 가 없습니다: $file"
    echo "  먼저 record 를 성공시키거나 DATASET_REPO_ID=team_em/<dataset_name> 으로 명시하세요."
    return 2
  fi

  # shellcheck disable=SC1090
  source "$file"

  if [[ -z "${DATASET_REPO_ID:-}" ]]; then
    echo "[error] last dataset pointer 에 DATASET_REPO_ID 가 없습니다: $file"
    return 2
  fi

  export DATASET_REPO_ID
  export DATASET_ROOT="${DATASET_ROOT:-}"
  echo "[dataset] using last DATASET_REPO_ID=${DATASET_REPO_ID}"
}
