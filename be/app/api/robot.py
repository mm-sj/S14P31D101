from fastapi import APIRouter
from pydantic import BaseModel
from typing import Optional
import json
from datetime import datetime, timezone

from app.core.state_manager import state_manager
from app.api.ws import broadcast

router = APIRouter(prefix="/api/robot", tags=["robot"])


# ===== 상태 조회 =====

@router.get("/health")
def get_health():
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "connected": True,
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
            "task_id": "test_task_999",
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
def post_command(cmd: RobotCommand):
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "task_id": "task_stub_001"
        }
    }


# ===== 긴급 정지 / 복귀 =====

@router.post("/e-stop")
def e_stop():
    # 상태 매니저 업데이트 (자동 로깅 트리거)
    state_manager.update_state({"e_stopped": True})
    return {
        "code": 0,
        "message": "e_stop executed",
        "data": None
    }


@router.post("/e-stop/resume")
def e_stop_resume():
    # 상태 매니저 업데이트
    state_manager.update_state({"e_stopped": False})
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