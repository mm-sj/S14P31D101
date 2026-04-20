#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"

usage() {
  cat <<'EOF'
Deprecated:
  ./scripts/lerobot/calibrate_pair.sh --pair <1|2> ...

신규 사용법:
  ./scripts/lerobot/calibrate_side.sh --side <left|right> ...
EOF
}

FORWARD_ARGS=()
PAIR_NUM=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --pair|-p)
      PAIR_NUM="${2:-}"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      FORWARD_ARGS+=("$1")
      shift
      ;;
  esac
done

case "$PAIR_NUM" in
  1) SIDE="left" ;;
  2) SIDE="right" ;;
  *)
    echo "[error] calibrate_pair.sh 는 더 이상 새 entrypoint가 아닙니다."
    echo "[error] --pair 는 1 또는 2 만 허용합니다."
    usage
    exit 1
    ;;
esac

echo "[warn] calibrate_pair.sh 는 deprecated 입니다. calibrate_side.sh 를 사용하세요."
exec "$ROOT_DIR/scripts/lerobot/calibrate_side.sh" --side "$SIDE" "${FORWARD_ARGS[@]}"
