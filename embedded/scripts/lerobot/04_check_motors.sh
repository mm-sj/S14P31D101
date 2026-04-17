#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="$ROOT_DIR/config/lerobot/teleop.env"
DEFAULT_CALIBRATION_DIR="$ROOT_DIR/calibration/lerobot/shared"
cd "$ROOT_DIR"

echo "[4/5] 모터 응답 확인"
echo

if [[ ! -f "$ENV_FILE" ]]; then
  echo "teleop 설정 파일이 없습니다: $ENV_FILE"
  echo "  cp config/lerobot/teleop.env.example config/lerobot/teleop.env"
  exit 1
fi

# shellcheck disable=SC1090
source "$ENV_FILE"

: "${ROBOT_PORT:?ROBOT_PORT is required}"
: "${ROBOT_ID:?ROBOT_ID is required}"
: "${TELEOP_PORT:?TELEOP_PORT is required}"
: "${TELEOP_ID:?TELEOP_ID is required}"

export HF_LEROBOT_CALIBRATION="${HF_LEROBOT_CALIBRATION:-$DEFAULT_CALIBRATION_DIR}"
ROBOT_CALIBRATION_DIR="${HF_LEROBOT_CALIBRATION}/robots/so_follower"
TELEOP_CALIBRATION_DIR="${HF_LEROBOT_CALIBRATION}/teleoperators/so_leader"

if uv run python scripts/lerobot/check_motors.py \
  --robot-port "$ROBOT_PORT" \
  --teleop-port "$TELEOP_PORT"; then
  echo
  echo "[판정]"
  echo "OK: leader/follower 포트에서 모터 1~6 응답이 확인되었습니다."
else
  echo
  echo "[판정]"
  echo "FAIL: 포트는 보여도 실제 모터 응답이 없거나, 잘못된 포트를 잡았을 수 있습니다."
  echo "다음 확인:"
  echo "- 02_check_port_owner.sh 로 포트를 누가 점유 중인지"
  echo "- ROBOT_PORT / TELEOP_PORT 가 뒤바뀌지 않았는지"
  echo "- 보드 전원과 모터 체인 케이블이 정상인지"
  echo "- 리더/팔로워를 하나씩만 연결해 포트를 다시 확인했는지"
  exit 1
fi

echo
read -r -p "이제 follower/leader를 아주 작게 도리도리해 연결 상태를 확인합니다. 계속하려면 ENTER (취소: Ctrl+C): "

uv run python scripts/lerobot/check_motion.py \
  --robot-port "$ROBOT_PORT" \
  --robot-id "$ROBOT_ID" \
  --teleop-port "$TELEOP_PORT" \
  --teleop-id "$TELEOP_ID" \
  --robot-calibration-dir "$ROBOT_CALIBRATION_DIR" \
  --teleop-calibration-dir "$TELEOP_CALIBRATION_DIR"

echo
echo "[판정]"
echo "OK: follower/leader 작은 동작 확인까지 완료되었습니다."
