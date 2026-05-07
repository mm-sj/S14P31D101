#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TELEOP_ENV="$ROOT_DIR/config/lerobot/teleop.env"
RECORD_ENV="$ROOT_DIR/config/lerobot/record.env"

cd "$ROOT_DIR"

if [[ ! -f "$RECORD_ENV" ]]; then
  echo "record 설정 파일이 없습니다: $RECORD_ENV"
  echo "  cp config/lerobot/record.env.example config/lerobot/record.env"
  exit 1
fi

DATASET_REPO_ID_OVERRIDE="${DATASET_REPO_ID:-}"
DATASET_ROOT_OVERRIDE="${DATASET_ROOT:-}"

if [[ -f "$TELEOP_ENV" ]]; then
  # shellcheck disable=SC1090
  source "$TELEOP_ENV"
fi
# shellcheck disable=SC1090
source "$RECORD_ENV"
[[ -n "$DATASET_REPO_ID_OVERRIDE" ]] && DATASET_REPO_ID="$DATASET_REPO_ID_OVERRIDE"
[[ -n "$DATASET_ROOT_OVERRIDE" ]] && DATASET_ROOT="$DATASET_ROOT_OVERRIDE"

# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/lib/dataset_env.sh"
load_last_dataset_if_needed

: "${DATASET_REPO_ID:?DATASET_REPO_ID is required}"

CMD=()
if [[ -x "$ROOT_DIR/.venv/bin/python" ]]; then
  CMD=("$ROOT_DIR/.venv/bin/python")
else
  CMD=(uv run python)
fi

CMD+=(
  scripts/lerobot/diagnostics/validate_dataset_fast.py
  "--repo-id=${DATASET_REPO_ID}"
)

if [[ -n "${DATASET_ROOT:-}" ]]; then
  CMD+=("--root=${DATASET_ROOT}")
fi

if [[ -n "${EXPECTED_CAMERA_KEYS:-}" ]]; then
  CMD+=("--expected-camera-keys=${EXPECTED_CAMERA_KEYS}")
fi

printf 'Running:'
printf ' %q' "${CMD[@]}"
printf '\n'

"${CMD[@]}"
