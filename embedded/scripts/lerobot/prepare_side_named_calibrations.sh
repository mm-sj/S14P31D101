#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DEFAULT_CALIBRATION_ROOT="$ROOT_DIR/calibration/lerobot/shared"
BACKUP_ROOT="$ROOT_DIR/calibration/lerobot/backups"

cd "$ROOT_DIR"

export HF_LEROBOT_CALIBRATION="${HF_LEROBOT_CALIBRATION:-$DEFAULT_CALIBRATION_ROOT}"
CALIBRATION_ROOT="$HF_LEROBOT_CALIBRATION"

mkdir -p "$BACKUP_ROOT"

copy_if_missing() {
  local src="$1"
  local dst="$2"

  if [[ ! -f "$src" ]]; then
    echo "[skip] source not found: $src"
    return 0
  fi

  if [[ -f "$dst" ]]; then
    echo "[skip] target already exists: $dst"
    return 0
  fi

  mkdir -p "$(dirname "$dst")"
  cp "$src" "$dst"
  echo "[copy] $src -> $dst"
}

TS="$(date +%Y%m%d_%H%M%S)"
BACKUP_DIR="$BACKUP_ROOT/side_name_migration_${TS}"
mkdir -p "$BACKUP_DIR"

echo "[info] calibration root: $CALIBRATION_ROOT"
echo "[info] backup dir: $BACKUP_DIR"
echo

if [[ -d "$CALIBRATION_ROOT" ]]; then
  cp -R "$CALIBRATION_ROOT/." "$BACKUP_DIR/" 2>/dev/null || true
fi

copy_if_missing \
  "$CALIBRATION_ROOT/robots/so_follower/my_follower.json" \
  "$CALIBRATION_ROOT/robots/so_follower/left_follower.json"

copy_if_missing \
  "$CALIBRATION_ROOT/teleoperators/so_leader/my_leader.json" \
  "$CALIBRATION_ROOT/teleoperators/so_leader/left_leader.json"

echo
echo "[done] 기존 단일-arm calibration 을 left_* 이름으로 복사했습니다."
echo "원본 my_* 파일은 그대로 남겨 두었습니다."
