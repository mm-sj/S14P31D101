#!/bin/bash
# --- ⚙️ 장비 ON/OFF 설정 (on 또는 off 입력) ---
FRONT_CAM="on"
TOUCH_PANEL="on"
SPEAKER_AND_MIC="on"
# ----------------------------------------

echo "🤖 1호기 가동 시작 (FrontCam:$FRONT_CAM, Panel:$TOUCH_PANEL, Spk_and_Mic:$SPEAKER_AND_MIC)"
uv run python run_master.py --node j1 --backend-ip 192.168.10.2 \
    --front-cam $FRONT_CAM --touch-panel $TOUCH_PANEL --speaker-and-mic $SPEAKER_AND_MIC
