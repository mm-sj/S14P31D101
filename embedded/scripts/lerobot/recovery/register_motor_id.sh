#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
cd "$ROOT_DIR"

CURRENT_ID=""
PORT=""
NEW_ID=""
BAUDRATE="${BAUDRATE:-1000000}"

usage() {
  cat <<'EOF'
사용법:
  ./scripts/lerobot/recovery/register_motor_id.sh --port <port> --new-id <id> [--current-id <id>] [--baudrate <baud>]

예시:
  # 단일 모터만 연결된 상태에서 자동 스캔 후 ID를 6으로 변경
  ./scripts/lerobot/recovery/register_motor_id.sh --port /dev/so101_left --new-id 6

  # 현재 ID를 이미 알고 있으면 직접 지정
  ./scripts/lerobot/recovery/register_motor_id.sh --port /dev/so101_left --current-id 3 --new-id 6

주의:
  - --current-id 를 생략하면, 대상 모터 하나만 단독 연결된 상태에서 자동 스캔합니다.
  - 같은 버스에 여러 모터가 연결돼 있으면 자동 스캔 모드는 실패하도록 막아둡니다.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --port)
      PORT="${2:-}"
      shift 2
      ;;
    --current-id)
      CURRENT_ID="${2:-}"
      shift 2
      ;;
    --new-id)
      NEW_ID="${2:-}"
      shift 2
      ;;
    --baudrate)
      BAUDRATE="${2:-}"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "알 수 없는 옵션: $1"
      echo
      usage
      exit 1
      ;;
  esac
done

if [[ -z "$PORT" || -z "$NEW_ID" ]]; then
  usage
  exit 1
fi

cmd=(
  uv run python scripts/lerobot/recovery/register_single_motor_id.py
  --port "$PORT"
  --new-id "$NEW_ID"
  --baudrate "$BAUDRATE"
)

if [[ -n "$CURRENT_ID" ]]; then
  cmd+=(--current-id "$CURRENT_ID")
fi

exec "${cmd[@]}"
