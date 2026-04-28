#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${1:-$ROOT_DIR/configs/pen_v1_train.env}"
LOCAL_PATH="${2:-}"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "[error] env file not found: $ENV_FILE"
  exit 1
fi

set -a
# shellcheck source=/dev/null
source "$ENV_FILE"
set +a

: "${POLICY_REPO_ID:?POLICY_REPO_ID is required}"

if [[ -z "$LOCAL_PATH" ]]; then
  LOCAL_PATH="${TRAIN_OUTPUT_DIR:?TRAIN_OUTPUT_DIR is required}/${TRAIN_JOB_NAME:?TRAIN_JOB_NAME is required}"
fi

if [[ ! -d "$LOCAL_PATH" ]]; then
  echo "[error] policy/output directory not found: $LOCAL_PATH"
  echo "사용법: bash scripts/40_upload_policy.sh <env-file> <local-path>"
  exit 1
fi

PRIVATE_FLAG=()
if [[ "${POLICY_PRIVATE:-true}" == "true" ]]; then
  PRIVATE_FLAG=(--private)
fi

echo "[upload] $LOCAL_PATH -> $POLICY_REPO_ID"
huggingface-cli upload "$POLICY_REPO_ID" "$LOCAL_PATH" . --repo-type=model "${PRIVATE_FLAG[@]}"

