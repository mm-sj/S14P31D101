#!/bin/bash
# --- ⚙️ 장비 ON/OFF 설정 (PC 테스트용은 모두 off 권장) ---
TOP_CAM="off"
FRONT_CAM="off"
TOUCH_PANEL="off"
SPEAKER_AND_MIC="off"

L_ARM="off"
R_ARM="off"
L_ARM_CAM="off"
R_ARM_CAM="off"
# ---------------------------------------------------

echo "💻 PC 통합 시뮬레이션 가동 (Individual Mock Mode)"
uv run python run_master.py --node all --mock-mode \
    --top-cam $TOP_CAM --front-cam $FRONT_CAM --touch-panel $TOUCH_PANEL --speaker-and-mic $SPEAKER_AND_MIC \
    --left-arm $L_ARM --right-arm $R_ARM \
    --left-arm-cam $L_ARM_CAM --right-arm-cam $R_ARM_CAM
