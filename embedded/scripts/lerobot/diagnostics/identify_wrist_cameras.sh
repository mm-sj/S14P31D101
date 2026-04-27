#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"

cd "$ROOT_DIR"

exec uv run python scripts/lerobot/diagnostics/identify_wrist_cameras.py \
  --env-file config/lerobot/teleop.env \
  "$@"
