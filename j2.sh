#!/bin/bash
# --- ⚙️ 장비 ON/OFF 설정 (on 또는 off 입력) ---
TOP_CAM="on"
L_ARM="on"
R_ARM="on"
L_ARM_CAM="on"
R_ARM_CAM="on"
# ----------------------------------------

echo "🦾 2호기 가동 시작 (TopCam:$TOP_CAM, L-Arm:$L_ARM, R-Arm:$R_ARM, L-ArmCam:$L_ARM_CAM, R-ArmCam:$R_ARM_CAM)"
uv run python run_master.py --node j2 \
    --top-cam $TOP_CAM \
    --left-arm $L_ARM --right-arm $R_ARM \
    --left-arm-cam $L_ARM_CAM --right-arm-cam $R_ARM_CAM
