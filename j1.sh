#!/bin/bash
# --- ⚙️ 장비 ON/OFF 설정 (on 또는 off 입력) ---
TOP_CAM="on"
FRONT_CAM="on"
TOUCH_PANEL="on"
SPEAKER_AND_MIC="on"
# ----------------------------------------

echo "🤖 1호기 가동 시작 (TopCam:$TOP_CAM, FrontCam:$FRONT_CAM, Panel:$TOUCH_PANEL, Spk_and_Mic:$SPEAKER_AND_MIC)"
uv run python run_master.py --node j1 --backend-ip 192.168.100.230 \
    --top-cam $TOP_CAM --front-cam $FRONT_CAM --touch-panel $TOUCH_PANEL --speaker-and-mic $SPEAKER_AND_MIC
