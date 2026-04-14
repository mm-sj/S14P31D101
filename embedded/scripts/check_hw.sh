#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "[deprecated] ./scripts/check_hw.sh -> ./scripts/lerobot/check_hw.sh" >&2

exec "$ROOT_DIR/scripts/lerobot/check_hw.sh" "$@"
