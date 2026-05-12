#!/bin/bash
# --- ⚙️ 장비 ON/OFF 설정 (on 또는 off 입력) ---
TOP_CAM="on"     # 의미 없음 — camera_daemon 이 D456 점유 + 1호기에서 YOLO 처리
L_ARM="on"
R_ARM="on"
L_ARM_CAM="on"
R_ARM_CAM="on"
POLICY_DAEMON="${POLICY_DAEMON:-on}"
# ----------------------------------------
# camera_daemon 은 시스템 표준 — run_master.py 가 항상 자동 기동.
#   D456 (Top) + wrist L/R 모두 점유 → /dev/shm 및 WS 8001 로 배포.
#   wrist_to_server / policy_daemon 모두 SHM 으로 프레임 수신 → baton-pass 불필요.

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

echo "🦾 2호기 가동 시작 (PolicyDaemon:$POLICY_DAEMON, L-Arm:$L_ARM, R-Arm:$R_ARM, L-ArmCam:$L_ARM_CAM, R-ArmCam:$R_ARM_CAM)"
uv run python run_master.py --node j2 \
    --top-cam $TOP_CAM \
    --left-arm $L_ARM --right-arm $R_ARM \
    --left-arm-cam $L_ARM_CAM --right-arm-cam $R_ARM_CAM
