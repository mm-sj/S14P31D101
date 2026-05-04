#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="$ROOT_DIR/configs/pen_v1_smoke.env"
UPDATE_CACHE=false

print_usage() {
  cat <<EOF
Usage:
  $(basename "$0") [ENV_FILE] [--update]
  $(basename "$0") [ENV_FILE] --option update

Options:
  --update            Sync the local LeRobot dataset cache from HuggingFace Hub before inspecting.
  --option update     Same as --update.
  -h, --help          Show this help.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --update)
      UPDATE_CACHE=true
      shift
      ;;
    --option)
      if [[ "${2:-}" != "update" ]]; then
        echo "[error] --option only supports: update"
        exit 2
      fi
      UPDATE_CACHE=true
      shift 2
      ;;
    -h|--help)
      print_usage
      exit 0
      ;;
    -*)
      echo "[error] unknown option: $1"
      print_usage
      exit 2
      ;;
    *)
      ENV_FILE="$1"
      shift
      ;;
  esac
done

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
if [[ "$UPDATE_CACHE" == "true" ]]; then
  ARGS+=("--update")
fi

PYTHON_BIN="${PYTHON_BIN:-python}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  PYTHON_BIN="python3"
fi

"$PYTHON_BIN" "$ROOT_DIR/scripts/inspect_dataset.py" "${ARGS[@]}"
