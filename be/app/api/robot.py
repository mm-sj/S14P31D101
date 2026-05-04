from fastapi import APIRouter, Depends
from pydantic import BaseModel
from typing import Optional
import json
import uuid
from datetime import datetime, timezone
from sqlmodel import Session

from app.core.state_manager import state_manager
from app.api.ws import broadcast
from app.core.database import get_session
from app.core.models import History
from app.core import jetson_bridge

router = APIRouter(prefix="/api/robot", tags=["robot"])


# ===== 상태 조회 =====

@router.get("/health")
def get_health():
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "connected": state_manager.get_state().get("real_connection", False),
            "uptime_sec": 0
        }
    }


@router.get("/state")
def get_state():
    """현재 로봇의 실시간 상태 반환 (인메모리 캐시에서 읽음)"""
    return {
        "code": 0,
        "message": "ok",
        "data": state_manager.get_state()
    }


# ===== 테스트용 API (FE 연동 확인용) =====

@router.post("/test/trigger-pending")
async def trigger_pending():
    """웹소켓으로 가짜 action_pending 알림을 강제로 쏨 (FE 토스트 테스트용)"""
    mock_alert = {
        "type": "action_pending",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "data": {
            "task_id": f"test_{uuid.uuid4().hex[:8]}",
            "action": "push",
            "target_object": "물병",
            "reason": "테스트: 거북목 감지됨!",
            "arm": "right",
            "tts_text": "자세 교정을 위해 물병을 앞으로 밀겠습니다.",
            "priority": 1,
            "countdown_sec": 3
        }
    }
    await broadcast(json.dumps(mock_alert))
    return {"message": "Mock action_pending broadcasted"}


# ===== 명령 =====

class CommandParams(BaseModel):
    destination: Optional[str] = None
    speed_limit: Optional[float] = None
    policy_name: Optional[str] = None
    description: Optional[str] = None


class RobotCommand(BaseModel):
    action: str
    target: str
    arm: Optional[str] = None
    params: Optional[CommandParams] = None


@router.post("/command")
async def post_command(cmd: RobotCommand, session: Session = Depends(get_session)):
    """로봇 명령 수신 -> DB 저장 -> 2호기로 릴레이"""
    import logging
    logger = logging.getLogger("app.api.robot")
    logger.info(f"📬 [API] 명령 수신: {cmd.action} target={cmd.target}")
    
    task_id = f"task_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}"
    
    # 1. DB에 이력 저장 (상태는 일단 pending)
    new_history = History(
        task_id=task_id,
        action=cmd.action,
        target=cmd.target,
        arm=cmd.arm or "auto",
        status="pending",
        timestamp=datetime.now(timezone.utc)
    )
    session.add(new_history)
    session.commit()
    
    # save_mode 이면 백엔드 자체 캡처 로직 실행 후 조기 종료
    if cmd.action == "save_mode" and cmd.target:
        from app.api.objects import execute_capture_logic
        try:
            result_msg = execute_capture_logic(cmd.target, session)
            logger.info(f"✅ 자율 캡처 완료: {result_msg}")
            await broadcast(json.dumps({"type": "notification", "message": result_msg}))
            return {"code": 0, "message": "save_mode executed", "data": {"task_id": task_id}}
        except Exception as e:
            logger.error(f"❌ 캡처 에러: {e}")
            await broadcast(json.dumps({"type": "notification", "message": f"캡처 실패: {str(e)}"}))
            return {"code": 500, "message": str(e), "data": None}
    
    # 2. 2호기로 명령 전송 (WebSocket Bridge 사용)
    payload = {
        "type": "command",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "data": {
            "task_id": task_id,
            "action": cmd.action,
            "target": cmd.target,
            "arm": cmd.arm,
            "params": cmd.params.dict() if cmd.params else {}
        }
    }
    
    success = await jetson_bridge.send_message(payload)
    
    if not success:
        new_history.status = "failed"
        new_history.error_message = "Failed to send command to Jetson"
        session.add(new_history)
        session.commit()
        return {"code": 4001, "message": "Jetson connection error", "data": None}

    return {
        "code": 0,
        "message": "command sent",
        "data": {
            "task_id": task_id
        }
    }


class ActionConfirmPayload(BaseModel):
    taskId: str
    decision: str  # 'confirm' | 'cancel'

@router.post("/action-confirm")
async def post_action_confirm(payload: ActionConfirmPayload, session: Session = Depends(get_session)):
    """프론트엔드 작업 승인/취소 처리"""
    import logging
    from sqlmodel import select
    logger = logging.getLogger("app.api.robot")
    
    statement = select(History).where(History.task_id == payload.taskId)
    task = session.exec(statement).first()
    
    if not task:
        logger.warning(f"⚠️ [API] 승인/취소 실패 - 태스크 없음: {payload.taskId}")
        return {"code": 404, "message": "Task not found", "data": None}
        
    if payload.decision == "cancel":
        logger.info(f"🚫 [API] 작업 취소됨: {payload.taskId}")
        task.status = "cancelled"
        session.commit()
        return {"code": 0, "message": "Action cancelled", "data": None}
        
    logger.info(f"✅ [API] 작업 승인됨: {payload.taskId} -> 2호기로 명령 전송")
    task.status = "running"
    session.commit()
    
    # 승인된 명령을 2호기로 전송
    command_payload = {
        "type": "command",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "data": {
            "task_id": task.task_id,
            "action": task.action,
            "target": task.target,
            "arm": task.arm,
            "params": {}
        }
    }
    
    success = await jetson_bridge.send_message(command_payload)
    if not success:
        task.status = "failed"
        task.error_message = "Failed to send to Jetson"
        session.commit()
        return {"code": 4001, "message": "Jetson connection error", "data": None}
        
    return {"code": 0, "message": "Action confirmed and sent", "data": None}


# ===== 긴급 정지 / 복귀 =====

@router.post("/e-stop")
async def e_stop():
    import logging
    logger = logging.getLogger("app.api.robot")
    logger.critical("🚨 [API] 웹으로부터 E-STOP 명령 수신! 🚨")
    
    # 1. 상태 매니저 업데이트
    state_manager.update_state({"e_stopped": True, "mode": "idle"})
    
    # 2. 2호기 로봇 서버로 긴급 정지 명령 전송 (server.py의 "e_stop" 타입과 일치)
    await jetson_bridge.send_message({
        "type": "e_stop",
        "data": {"e_stopped": True}
    })
    
    return {
        "code": 0,
        "message": "e_stop executed",
        "data": None
    }


@router.post("/e-stop/resume")
async def e_stop_resume():
    import logging
    logger = logging.getLogger("app.api.robot")
    logger.info("🔓 [API] 웹으로부터 Resume(해제) 명령 수신!")
    
    # 1. 상태 매니저 업데이트
    state_manager.update_state({"e_stopped": False})
    
    # 2. 2호기 로봇 서버로 정지 해제 명령 전송 (server.py의 "e_stop_resume" 타입과 일치)
    await jetson_bridge.send_message({
        "type": "e_stop_resume",
        "data": {"e_stopped": False}
    })
    
    return {
        "code": 0,
        "message": "e_stop resumed",
        "data": None
    }


# ===== 액션 승인/취소 =====

class ActionConfirm(BaseModel):
    task_id: str
    decision: str  # "confirm" | "cancel"


@router.post("/action-confirm")
def action_confirm(body: ActionConfirm):
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "task_id": body.task_id,
            "decision": body.decision
        }
    }


# ===== 모드 전환 =====

class ModeSwitch(BaseModel):
    mode: str  # "outing" | "focus" | "movie" | "game"


_current_mode = "idle"


@router.get("/mode")
def get_mode():
    return {
        "code": 0,
        "message": "ok",
        "data": {"mode": _current_mode}
    }


@router.post("/mode")
def set_mode(body: ModeSwitch):
    global _current_mode
    _current_mode = body.mode
    return {
        "code": 0,
        "message": "ok",
        "data": {"mode": _current_mode}
    }