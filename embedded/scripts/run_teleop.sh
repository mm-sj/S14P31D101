#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "[deprecated] ./scripts/run_teleop.sh -> ./scripts/lerobot/run_teleop.sh" >&2

exec "$ROOT_DIR/scripts/lerobot/run_teleop.sh" "$@"
