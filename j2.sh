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

# S14P31D101-363: TaskDoneChecker 진단 (ACT done_pose 들썩임 측정용)
# 끄려면 두 줄 주석. (TASK_STABLE_THRESHOLD / TOLERANCE 는 production/*.env 가 우선이라 여기서 export 무용 — 그쪽에서 관리.)
export TASK_DEBUG_POSE_DIAG=1
export TASK_DEBUG_CSV=/tmp/task_motors.csv

export POLICY_DAEMON

# 시연용 ACT 정책 사전 캐시 — daemon 부팅 시 cold load 완료 후 socket 오픈.
# 미설정 시 첫 mode_switch 때 cold load(~16s) 발생. 아래 목록은 MODE_STEPS 전체 프로필.
# (kboard_create_bimanual 은 POLICY_DAEMON_PROFILE 기본값으로 이미 포함)
export POLICY_PROFILES_PRELOAD="${POLICY_PROFILES_PRELOAD:-buds_remove,card_remove,wm_remove,game_mode_bimanual}"

# S14P31D101-363: 모든 자식 stdout/stderr 를 /tmp/j2.log 로 tee → 진단용.
# - PYTHONUNBUFFERED=1: Python 출력 buffering 끔 (실시간 tee).
# - `: > "$LOG"`: 매 실행마다 truncate (이전 잔재 헷갈림 방지).
LOG="/tmp/j2.log"
: > "$LOG"
export PYTHONUNBUFFERED=1
echo "[j2.sh] log -> $LOG" | tee -a "$LOG"

echo "🦾 2호기 가동 시작 (PolicyDaemon:$POLICY_DAEMON, L-Arm:$L_ARM, R-Arm:$R_ARM, L-ArmCam:$L_ARM_CAM, R-ArmCam:$R_ARM_CAM)" | tee -a "$LOG"
uv run python run_master.py --node j2 \
    --top-cam $TOP_CAM \
    --left-arm $L_ARM --right-arm $R_ARM \
    --left-arm-cam $L_ARM_CAM --right-arm-cam $R_ARM_CAM 2>&1 | tee -a "$LOG"
