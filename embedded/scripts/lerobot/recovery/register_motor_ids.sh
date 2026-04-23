#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
cd "$ROOT_DIR"

PORT=""
TARGET_IDS=""
BAUDRATE="${BAUDRATE:-1000000}"

usage() {
  cat <<'EOF'
사용법:
  ./scripts/lerobot/recovery/register_motor_ids.sh --port <port> --target-ids <csv> [--baudrate <baud>]

예시:
  # 그리퍼만 6번으로 등록
  ./scripts/lerobot/recovery/register_motor_ids.sh --port /dev/so101_left --target-ids 6

  # 1번, 3번, 5번 모터를 순서대로 등록
  ./scripts/lerobot/recovery/register_motor_ids.sh --port /dev/so101_left --target-ids 1,3,5

  # 전체 다시 등록
  ./scripts/lerobot/recovery/register_motor_ids.sh --port /dev/so101_left --target-ids 1,2,3,4,5,6

주의:
  - 새 모터는 같은 기본 ID로 오는 경우가 많으므로, 각 단계마다 대상 모터 하나만 단독 연결하는 방식이 가장 안전합니다.
  - 이 스크립트는 target ID 목록을 받아 하나씩 안내하면서 register_motor_id.sh 를 호출합니다.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --port)
      PORT="${2:-}"
      shift 2
      ;;
    --target-ids)
      TARGET_IDS="${2:-}"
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

if [[ -z "$PORT" || -z "$TARGET_IDS" ]]; then
  usage
  exit 1
fi

IFS=',' read -r -a ids <<<"$TARGET_IDS"
if [[ "${#ids[@]}" -eq 0 ]]; then
  echo "--target-ids 가 비어 있습니다."
  exit 1
fi

for raw_id in "${ids[@]}"; do
  id="$(echo "$raw_id" | xargs)"
  if [[ ! "$id" =~ ^[0-9]+$ ]]; then
    echo "잘못된 target id: $raw_id"
    exit 1
  fi
done

echo "[info] port=$PORT baudrate=$BAUDRATE"
echo "[info] target ids: ${ids[*]}"
echo
echo "[안내] 각 target id 단계마다 해당 모터 하나만 단독 연결하세요."
echo "[안내] 이미 등록된 모터를 건드리고 싶지 않으면 그 단계에서 'n' 으로 취소하면 됩니다."
echo

for raw_id in "${ids[@]}"; do
  id="$(echo "$raw_id" | xargs)"
  echo "=================================================="
  echo "  target id = $id"
  echo "=================================================="
  echo "이 ID로 등록할 모터 하나만 연결한 뒤 ENTER 를 누르세요."
  echo "이번 단계만 건너뛰려면 s 를 입력하세요."
  read -r -p "> " answer
  if [[ "$answer" == "s" || "$answer" == "S" ]]; then
    echo "[skip] target id $id"
    echo
    continue
  fi

  bash "$ROOT_DIR/scripts/lerobot/recovery/register_motor_id.sh" \
    --port "$PORT" \
    --new-id "$id" \
    --baudrate "$BAUDRATE"
  echo
done
