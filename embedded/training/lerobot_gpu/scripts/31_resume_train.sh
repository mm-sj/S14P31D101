#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${1:-$ROOT_DIR/configs/pen_v1_train.env}"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "[error] env file not found: $ENV_FILE"
  exit 1
fi

TRAIN_RESUME=true bash "$ROOT_DIR/scripts/30_train.sh" "$ENV_FILE"

