from fastapi import APIRouter
from pydantic import BaseModel
from typing import Optional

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
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "mode": "idle",
            "brain": "local",
            "connection": "connected",
            "current_task": None,
            "joint_state": {
                "left": {"angles": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0], "gripper": 0.0},
                "right": {"angles": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0], "gripper": 0.0}
            },
            "task_queue": [],
            "e_stopped": False,
            "timestamp": "2026-04-27T10:00:00.000Z"
        }
    }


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
    # TODO: 2호기 /robot/e-stop 호출 로직 추가
    return {
        "code": 0,
        "message": "e_stop executed",
        "data": None
    }


@router.post("/e-stop/resume")
def e_stop_resume():
    # TODO: 2호기 /robot/e-stop/resume 호출 로직 추가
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