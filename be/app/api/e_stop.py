"""E-Stop API.

E-Stop 발동/해제 시 3개의 대상에 동시 전파:
    jetson_two   → 2호기 로봇 (실제 정지 명령)
    dashboard    → FE 웹 대시보드 (사용자 알림)
    jetson_one   → 1호기 LCD (화면 갱신)
"""
import logging

from fastapi import APIRouter

from app.core import jetson_bridge
from app.core.outbound import dashboard, jetson_one, jetson_two
from app.core.state_manager import state_manager

router = APIRouter()
logger = logging.getLogger("app.api.e_stop")


@router.post("/api/e-stop")
async def e_stop():
    logger.critical("🚨 [API] /api/e-stop 호출됨! 긴급 정지 발동 🚨")

    state_manager.update_state({"e_stopped": True, "mode": "idle"})

    await jetson_two.send_estop(reason="Web UI Button")
    await dashboard.broadcast_notification("🚨 [백엔드] 긴급 정지(E-STOP)가 발동되었습니다! 🚨")
    await dashboard.broadcast_estop(True)
    await jetson_one.show_estop(reason="Web UI Button")

    # E-Stop 시 BE state 는 mode=idle 이지만 FE store 와 어긋남 — mode_change 도 함께 broadcast
    await jetson_bridge.broadcast_to_fe({
        "type": "mode_change",
        "data": {"mode": "idle"},
    })
    # 1호기 MODE_STATE 도 idle 로 동기. vision 프로세스 focus 가드 즉시 해제용.
    await jetson_one.push_mode_change("idle")

    return {"status": "stopped", "e_stop": True}


@router.post("/api/e-stop/resume")
async def e_stop_resume():
    logger.info("🔓 [API] /api/e-stop/resume 호출됨! 정지 해제")

    state_manager.update_state({"e_stopped": False})

    await jetson_two.send_estop_resume()
    await dashboard.broadcast_notification("✅ [백엔드] 긴급 정지(E-STOP)가 해제되었습니다.")
    await dashboard.broadcast_estop(False)
    await jetson_one.hide_estop()

    return {"status": "resumed", "e_stop": False}
