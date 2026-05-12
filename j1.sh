#!/bin/bash
# --- ⚙️ 장비 ON/OFF 설정 (on 또는 off 입력) ---
FRONT_CAM="on"
TOUCH_PANEL="on"
SPEAKER_AND_MIC="on"
# ----------------------------------------

# torch 2.10 (dustynv) 가 libcudss 를 요구하지만 JetPack apt 에 미포함.
# pip 의 nvidia-cudss-cu12 wheel 이 venv site-packages 에 .so 를 두므로 PATH 추가.
# 절대경로 사용 — run_master.py 가 vision 서브프로세스를 cwd="embedded" 로 띄우므로
# 상대경로(./embedded/...) 는 이중경로(embedded/embedded/...) 로 풀려 미스매치.
J1_DIR="$(cd "$(dirname "$0")" && pwd)"
export LD_LIBRARY_PATH="${J1_DIR}/embedded/.venv/lib/python3.10/site-packages/nvidia/cu12/lib:${LD_LIBRARY_PATH}"

cd "$J1_DIR"
echo "🤖 1호기 가동 시작 (FrontCam:$FRONT_CAM, Panel:$TOUCH_PANEL, Spk_and_Mic:$SPEAKER_AND_MIC)"
"${J1_DIR}/embedded/.venv/bin/python" "${J1_DIR}/run_master.py" --node j1 --backend-ip 192.168.10.2 \
    --front-cam $FRONT_CAM --touch-panel $TOUCH_PANEL --speaker-and-mic $SPEAKER_AND_MIC
