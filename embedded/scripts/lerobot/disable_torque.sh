#!/usr/bin/env bash
#
# SO-101 follower 토크 OFF — 외출/식사 등 ACT 정책 종료 후 손으로 rest pose
# 정돈하기 위한 도구. record_with_safety.py 의 keep_torque patch 가 정책 끝난
# 뒤에도 토크를 유지하기 때문에, 손으로 팔을 움직이려면 별도 토크 OFF 필요.
#
# usage:
#     ./scripts/lerobot/disable_torque.sh --side left
#     ./scripts/lerobot/disable_torque.sh --side right
#
# 동작:
#     robot.env 의 ARM_<SIDE>_ROBOT_PORT / ID 를 export 한 뒤,
#     SO101FollowerConfig(disable_torque_on_disconnect=True) 로 connect → disconnect
#     하면서 lerobot 표준 disconnect 경로가 토크를 OFF.

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"

REQUESTED_SIDE=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --side)
      REQUESTED_SIDE="${2:-}"
      shift 2
      ;;
    -h|--help)
      grep -E '^# ' "${BASH_SOURCE[0]}" | sed 's/^# \?//'
      exit 0
      ;;
    *)
      echo "usage: $0 --side <left|right>" >&2
      exit 2
      ;;
  esac
done

if [[ -z "$REQUESTED_SIDE" ]]; then
  echo "usage: $0 --side <left|right>" >&2
  exit 2
fi

ROBOT_ENV="$ROOT_DIR/config/lerobot/robot.env"
if [[ ! -f "$ROBOT_ENV" ]]; then
  echo "robot.env 없음: $ROBOT_ENV" >&2
  exit 1
fi

# robot.env 의 ARM_*_ROBOT_PORT / ID 등을 export 시키기 위해 set -a
set -a
# shellcheck disable=SC1090
source "$ROBOT_ENV"
set +a

case "$REQUESTED_SIDE" in
  left)
    export ROBOT_PORT="${ARM_LEFT_ROBOT_PORT:?ARM_LEFT_ROBOT_PORT 미설정}"
    export ROBOT_ID="${ARM_LEFT_ROBOT_ID:?ARM_LEFT_ROBOT_ID 미설정}"
    ;;
  right)
    export ROBOT_PORT="${ARM_RIGHT_ROBOT_PORT:?ARM_RIGHT_ROBOT_PORT 미설정}"
    export ROBOT_ID="${ARM_RIGHT_ROBOT_ID:?ARM_RIGHT_ROBOT_ID 미설정}"
    ;;
  *)
    echo "invalid side: $REQUESTED_SIDE (left|right)" >&2
    exit 2
    ;;
esac

echo "[disable_torque] side=$REQUESTED_SIDE port=$ROBOT_PORT id=$ROBOT_ID"

exec uv run python - <<'PY'
import os
import sys

from lerobot.robots.so_follower.config_so_follower import SO101FollowerConfig
from lerobot.robots.so_follower.so_follower import SOFollower

port = os.environ["ROBOT_PORT"]
robot_id = os.environ["ROBOT_ID"]

# disable_torque_on_disconnect=True 로 명시. record_with_safety.py 의
# apply_keep_torque_on_disconnect_patch 는 같은 프로세스 내에서만 적용되므로
# 본 스크립트(별 프로세스)는 영향받지 않고 표준 disconnect 시 토크 OFF.
config = SO101FollowerConfig(
    port=port,
    id=robot_id,
    cameras={},
    disable_torque_on_disconnect=True,
)
robot = SOFollower(config)
try:
    robot.connect(calibrate=False)
finally:
    robot.disconnect()

print(f"[disable_torque] OK — torque disabled on {port} ({robot_id})")
sys.exit(0)
PY
