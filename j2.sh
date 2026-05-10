#!/bin/bash
# --- ⚙️ 장비 ON/OFF 설정 (on 또는 off 입력) ---
TOP_CAM="on"
L_ARM="on"
R_ARM="on"
L_ARM_CAM="on"
R_ARM_CAM="on"
POLICY_DAEMON="${POLICY_DAEMON:-on}"
# ----------------------------------------

# policy daemon keeps LeRobot cameras open while warm. Only disable senders for
# cameras the daemon actually opens (front + wrist_left for buds_left policy).
# wrist_right is NOT in the policy's robot.cameras → keep wrist_to_server alive
# for that side so FE still sees arm-right.
if [ "$POLICY_DAEMON" = "on" ]; then
    TOP_CAM="off"
    L_ARM_CAM="off"
    # R_ARM_CAM stays on — daemon doesn't open right wrist for buds_left
fi

# wrist 카메라 by-path 로드 — 미설정 시 wrist sender 가 정수 인덱스 fallback 으로
# D456 의 /dev/video* 노드를 잘못 점유해 Top 카메라가 EBUSY 로 죽는다.
# `sh j2.sh` (dash) 호환 위해 POSIX `[ ]` + `.` 사용.
HOST_LOCAL_ENV="$(cd "$(dirname "$0")" && pwd)/embedded/config/lerobot/host.local.env"
if [ -f "$HOST_LOCAL_ENV" ]; then
    set -a
    # shellcheck disable=SC1090
    . "$HOST_LOCAL_ENV"
    set +a
fi

export POLICY_DAEMON

echo "🦾 2호기 가동 시작 (PolicyDaemon:$POLICY_DAEMON, TopCam:$TOP_CAM, L-Arm:$L_ARM, R-Arm:$R_ARM, L-ArmCam:$L_ARM_CAM, R-ArmCam:$R_ARM_CAM)"
uv run python run_master.py --node j2 \
    --top-cam $TOP_CAM \
    --left-arm $L_ARM --right-arm $R_ARM \
    --left-arm-cam $L_ARM_CAM --right-arm-cam $R_ARM_CAM
