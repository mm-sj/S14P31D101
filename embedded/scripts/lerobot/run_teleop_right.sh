#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"

PAIR_INDEX=2 "$ROOT_DIR/scripts/lerobot/run_teleop.sh"
