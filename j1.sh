#!/bin/bash
# --- ⚙️ 장비 ON/OFF 설정 (on 또는 off 입력) ---
FRONT_CAM="on"
TOUCH_PANEL="on"
SPEAKER_AND_MIC="on"
POSTURE_CONFIG="test"   # prod=30분 / test=10초
# 2호기 LAN 직결 IP — robot-server WS (ws_publisher) + camera_daemon WS (top_yolo_runner) 둘 다
export BACKEND_HOST="192.168.10.2"
export CAMERA_DAEMON_REMOTE_HOST="192.168.10.2"
""""
# ----------------------------------------
# camera_daemon 은 시스템 표준 — run_master.py 가 항상 자동 기동.
#   1호기: D405 점유 + 자체 자세 감지용 SHM 배포
#   2호기: D456 (WS 노출) + wrist L/R 점유 + SHM 배포
# 1호기 top_yolo_runner 가 2호기 D456 을 네트워크로 받아 YOLO (2호기 GPU 부담 분산).

# torch 2.10 (dustynv) 가 libcudss 를 요구하지만 JetPack apt 에 미포함.
# pip 의 nvidia-cudss-cu12 wheel 이 venv site-packages 에 .so 를 두므로 PATH 추가.
# 절대경로 사용 — run_master.py 가 vision 서브프로세스를 cwd="embedded" 로 띄우므로
# 상대경로(./embedded/...) 는 이중경로(embedded/embedded/...) 로 풀려 미스매치.
J1_DIR="$(cd "$(dirname "$0")" && pwd)"
export LD_LIBRARY_PATH="${J1_DIR}/embedded/.venv/lib/python3.10/site-packages/nvidia/cu12/lib:${LD_LIBRARY_PATH}"

cd "$J1_DIR"
echo "🤖 1호기 가동 시작 (FrontCam:$FRONT_CAM, Panel:$TOUCH_PANEL, Spk_and_Mic:$SPEAKER_AND_MIC)"
"${J1_DIR}/embedded/.venv/bin/python" "${J1_DIR}/run_master.py" --node j1 --backend-ip 192.168.10.2 \
    --front-cam $FRONT_CAM --touch-panel $TOUCH_PANEL --speaker-and-mic $SPEAKER_AND_MIC \
    --posture-config $POSTURE_CONFIG
