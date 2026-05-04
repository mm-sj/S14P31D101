from fastapi import APIRouter
import logging
from app.core.state_manager import state_manager
from app.core import jetson_bridge

router = APIRouter()
logger = logging.getLogger("app.api.e_stop")

@router.post("/api/e-stop")
async def e_stop():
    logger.critical("🚨 [API] /api/e-stop 호출됨! 긴급 정지 발동 🚨")
    
    # 1. 상태 매니저 업데이트
    state_manager.update_state({"e_stopped": True, "mode": "idle"})
    
    # 2. 2호기 로봇 서버로 명령 전송
    await jetson_bridge.send_message({
        "type": "e_stop",
        "data": {"e_stopped": True, "reason": "Web UI Button"}
    })
    
    # 3. 프론트엔드 시스템 로그로 알림 전송 및 e_stop 이벤트 브로드캐스트
    await jetson_bridge.broadcast_to_fe({
        "type": "notification",
        "message": "🚨 [백엔드] 긴급 정지(E-STOP)가 발동되었습니다! 🚨"
    })
    await jetson_bridge.broadcast_to_fe({
        "type": "e_stop",
        "data": {"eStopped": True}
    })
    
    return {"status": "stopped", "e_stop": True}


@router.post("/api/e-stop/resume")
async def e_stop_resume():
    logger.info("🔓 [API] /api/e-stop/resume 호출됨! 정지 해제")
    
    # 1. 상태 매니저 업데이트
    state_manager.update_state({"e_stopped": False})
    
    # 2. 2호기 로봇 서버로 해제 명령 전송
    await jetson_bridge.send_message({
        "type": "e_stop_resume",
        "data": {"e_stopped": False}
    })
    
    # 3. 프론트엔드 시스템 로그로 알림 전송 및 e_stop 이벤트 브로드캐스트
    await jetson_bridge.broadcast_to_fe({
        "type": "notification",
        "message": "✅ [백엔드] 긴급 정지(E-STOP)가 해제되었습니다."
    })
    await jetson_bridge.broadcast_to_fe({
        "type": "e_stop",
        "data": {"eStopped": False}
    })
    
    return {"status": "resumed", "e_stop": False}