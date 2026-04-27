#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"

TELEOP_ENABLE_CAMERAS=true "$ROOT_DIR/scripts/lerobot/10_run_teleop.sh"
