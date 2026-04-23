#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
DEFAULT_CALIBRATION_ROOT="$ROOT_DIR/calibration/lerobot/shared"
BACKUP_ROOT="$ROOT_DIR/calibration/lerobot/backups"

FORCE_RECALIBRATE=false

if [[ "${1:-}" == "--force" ]]; then
  FORCE_RECALIBRATE=true
  shift
fi

ROLE="${1:-}"
SIDE="${2:-}"
PORT="${3:-}"

if [[ -z "$ROLE" || -z "$SIDE" || -z "$PORT" ]]; then
  echo "사용법:"
  echo "  이 스크립트는 내부 구현용입니다. 일반적으로는 아래 진입점을 사용하세요."
  echo "  ./scripts/lerobot/40_calibrate_side.sh --side <left|right> [--leader|--follower|--both]"
  echo
  echo "예시:"
  echo "  ./scripts/lerobot/40_calibrate_side.sh --side right --follower"
  echo "  ./scripts/lerobot/40_calibrate_side.sh --force --side right --follower"
  echo "  ./scripts/lerobot/40_calibrate_side.sh --side right --leader"
  exit 1
fi

if [[ "$ROLE" != "follower" && "$ROLE" != "leader" ]]; then
  echo "role 은 follower 또는 leader 여야 합니다."
  exit 1
fi

if [[ "$SIDE" != "left" && "$SIDE" != "right" ]]; then
  echo "side 는 left 또는 right 여야 합니다."
  exit 1
fi

cd "$ROOT_DIR"

if ! command -v uv >/dev/null 2>&1; then
  echo "uv command not found."
  exit 1
fi

export HF_LEROBOT_CALIBRATION="${HF_LEROBOT_CALIBRATION:-$DEFAULT_CALIBRATION_ROOT}"
CALIBRATION_ROOT="$HF_LEROBOT_CALIBRATION"

if [[ "$ROLE" == "follower" ]]; then
  CALIBRATION_DIR="$CALIBRATION_ROOT/robots/so_follower"
  ARM_ID="follower_${SIDE}"
else
  CALIBRATION_DIR="$CALIBRATION_ROOT/teleoperators/so_leader"
  ARM_ID="leader_${SIDE}"
fi

mkdir -p "$CALIBRATION_DIR"
mkdir -p "$BACKUP_ROOT"

TARGET_FPATH="$CALIBRATION_DIR/${ARM_ID}.json"

echo "[info] calibration root: $CALIBRATION_ROOT"
echo "[info] target file: $TARGET_FPATH"
echo "[info] role=$ROLE side=$SIDE id=$ARM_ID port=$PORT"
echo

if [[ -f "$TARGET_FPATH" ]]; then
  TS="$(date +%Y%m%d_%H%M%S)"
  BACKUP_FPATH="$BACKUP_ROOT/${ARM_ID}.${TS}.json"
  if [[ "$FORCE_RECALIBRATE" == "true" ]]; then
    mv "$TARGET_FPATH" "$BACKUP_FPATH"
    echo "[backup] 기존 calibration 파일을 백업 위치로 이동했습니다:"
    echo "  $BACKUP_FPATH"
    echo "[info] --force 옵션으로 새 calibration 을 강제로 다시 수행합니다."
    echo
  else
    cp "$TARGET_FPATH" "$BACKUP_FPATH"
    echo "[backup] 기존 calibration 파일을 백업했습니다:"
    echo "  $BACKUP_FPATH"
    echo "[info] 기존 calibration 파일이 있으므로, 이어지는 LeRobot 프롬프트에서"
    echo "       ENTER = 기존 파일 사용, c = 새로 calibration 입니다."
    echo
  fi
fi

uv run python scripts/lerobot/calibration/internal/calibrate_arm.py \
  --role "$ROLE" \
  --port "$PORT" \
  --id "$ARM_ID" \
  --calibration-dir "$CALIBRATION_DIR"
