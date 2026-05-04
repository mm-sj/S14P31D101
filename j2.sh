#!/bin/bash
# --- ⚙️ 장비 ON/OFF 설정 (on 또는 off 입력) ---
L_ARM="on"
R_ARM="on"
L_WRIST="on"
R_WRIST="on"
# ----------------------------------------

echo "🦾 2호기 가동 시작 (L-Arm:$L_ARM, R-Arm:$R_ARM, L-Wrist:$L_WRIST, R-Wrist:$R_WRIST)"
uv run python run_master.py --node j2 \
    --left-arm $L_ARM --right-arm $R_ARM \
    --left-wrist-cam $L_WRIST --right-wrist-cam $R_WRIST
