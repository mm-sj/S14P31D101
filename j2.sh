#!/bin/bash
# --- ⚙️ 장비 ON/OFF 설정 (on 또는 off 입력) ---
L_ARM="off"
R_ARM="off"
L_ARM_CAM="off"
R_ARM_CAM="off"
# ----------------------------------------

echo "🦾 2호기 가동 시작 (L-Arm:$L_ARM, R-Arm:$R_ARM, L-ArmCam:$L_ARM_CAM, R-ArmCam:$R_ARM_CAM)"
uv run python run_master.py --node j2 \
    --left-arm $L_ARM --right-arm $R_ARM \
    --left-arm-cam $L_ARM_CAM --right-arm-cam $R_ARM_CAM
