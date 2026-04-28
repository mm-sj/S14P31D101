#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${1:-$ROOT_DIR/configs/pen_v1_smoke.env}"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "[error] env file not found: $ENV_FILE"
  exit 1
fi

set -a
# shellcheck source=/dev/null
source "$ENV_FILE"
set +a

: "${DATASET_REPO_ID:?DATASET_REPO_ID is required}"

ARGS=("--repo-id" "$DATASET_REPO_ID")
if [[ -n "${DATASET_ROOT:-}" ]]; then
  ARGS+=("--root" "$DATASET_ROOT")
fi
if [[ -n "${EXPECTED_CAMERA_KEYS:-}" ]]; then
  ARGS+=("--expected-camera-keys" "$EXPECTED_CAMERA_KEYS")
fi

python "$ROOT_DIR/scripts/inspect_dataset.py" "${ARGS[@]}"

