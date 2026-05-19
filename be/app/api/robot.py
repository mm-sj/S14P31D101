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
from app.core.config import is_mock_mode
from app.core.mock_generator import mock_gen
import asyncio

router = APIRouter(prefix="/api/robot", tags=["robot"])

_current_mode = "idle"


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
    
    # e_stop이면 긴급 정지 로직 즉시 실행
    if cmd.action == "e_stop":
        from app.api.e_stop import e_stop
        await e_stop()
        new_history.status = "completed"
        session.commit()
        return {"code": 0, "message": "e_stop executed", "data": {"task_id": task_id}}
        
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
    
    # 실제 장비 연결 실패 시 처리
    if not success:
        import os
        mock_l_arm = os.getenv("MOCK_LEFT_ARM", "false").lower() == "true"
        mock_r_arm = os.getenv("MOCK_RIGHT_ARM", "false").lower() == "true"

        # 시뮬레이션 모드라면 에러를 무시하고 진행 — MOCK_MODE 가 true 일 때만 fine-grained 토글 유효.
        if is_mock_mode() and (mock_l_arm or mock_r_arm):
            print("⚠️ [PostCommand] Jetson 미연결 상태이나 Mock 모드이므로 계속 진행합니다.")
        else:
            new_history.status = "failed"
            new_history.error_message = "Failed to send command to Jetson"
            session.add(new_history)
            session.commit()
            return {"code": 4001, "message": "Jetson connection error", "data": None}

    # 프론트엔드에 action_pending 알림 전송 (팝업용)
    pending_payload = {
        "type": "action_pending",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "data": {
            "taskId": task_id,
            "action": cmd.action,
            "targetObject": cmd.target,
            "arm": cmd.arm or "auto",
            "ttsText": cmd.params.description if cmd.params else f"{cmd.action} 실행 중..."
        }
    }
    await broadcast(json.dumps(pending_payload, ensure_ascii=False))

    # 모드 변경 명령인 경우 전역 모드 업데이트 및 프론트엔드에 mode_change 알림
    if cmd.action == "mode_switch":
        global _current_mode
        _current_mode = cmd.target
        await broadcast(json.dumps({
            "type": "mode_change",
            "data": {"mode": cmd.target}
        }))
        # 1호기 MODE_STATE 동기화 — FE 클릭 경로에서 vision_to_server.py focus 가드 통과용.
        from app.core.outbound import jetson_one
        await jetson_one.push_mode_change(cmd.target)

    # 프론트엔드 연동 테스트를 위해 백그라운드에서 가짜 로봇 동작(task_status) 이벤트 발생
    # MOCK_MODE 가드: 운영 실행(j1/j2.sh)에선 가짜 task_status 생성 안 함.
    if is_mock_mode():
        asyncio.create_task(mock_gen.trigger_mock_task(task_id, cmd.action, cmd.target))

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
    
    # 3. FE 시스템 로그에 상세 출력
    await broadcast(json.dumps({
        "type": "log",
        "data": {"level": "critical", "message": "🚨 [긴급 정지 발동] 사유: 웹 UI 긴급정지 버튼 클릭"}
    }, ensure_ascii=False))
    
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
    
    # 3. FE 시스템 로그에 상세 출력
    await broadcast(json.dumps({
        "type": "log",
        "data": {"level": "info", "message": "🟢 [긴급 정지 해제] 로봇 상태 복귀 완료"}
    }, ensure_ascii=False))
    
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


@router.get("/mode")
def get_mode():
    return {
        "code": 0,
        "message": "ok",
        "data": {"mode": _current_mode}
    }


@router.post("/mode")
async def set_mode(body: ModeSwitch, session: Session = Depends(get_session)):
    """모드 전환 — 2호기 server.py 의 MODE_STEPS 시퀀스 (예: outing → buds_left ACT) 까지 트리거.

    이전 코드는 _current_mode 캐시만 갱신했지만, 그러면 lerobot 정책이 안 돌아 시연 시
    "외출 클릭 → 로봇 무동작" 결함. /command 라우트 (action=mode_switch) 와 같은 패턴으로
    history DB 저장 + jetson_bridge.send_message + mock fallback + e_stop 차단 적용.

    FE mode_change broadcast 는 여기서 직접 송출. 과거에는 jetson_bridge 가 2호기 server.py
    의 status 회신을 받아서 처리한다고 가정했지만, server.py 의 run_mode_sequence 는
    task_status 만 broadcast 하고 status 는 안 보내므로 회신이 영영 안 옴 →
    LCD 터치/`/mode` 경로의 FE 가 침묵하던 결함. /command 라우트와 동일 패턴으로 직접 broadcast.
    """
    import logging
    import os as _os
    logger = logging.getLogger("app.api.robot")
    global _current_mode

    # e_stop 상태에서 mode_switch 차단 (idle 전환만 허용 — 안전성)
    if state_manager.get_state().get("e_stopped") and body.mode != "idle":
        logger.warning(f"⚠️ [/mode] e_stop active — mode_switch '{body.mode}' blocked")
        return {"code": 4002, "message": "e_stop active — mode switch blocked", "data": None}

    task_id = f"mode_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}"
    logger.info(f"📬 [/mode] mode_switch 수신: {body.mode} (task_id={task_id})")

    # 1. History DB 저장 (mode_switch 도 이력으로 추적)
    new_history = History(
        task_id=task_id,
        action="mode_switch",
        target=body.mode,
        arm="auto",
        status="pending",
        timestamp=datetime.now(timezone.utc),
    )
    session.add(new_history)
    session.commit()

    # 2. 2호기 server.py 로 mode_switch 명령 송출 (run_mode_sequence 트리거)
    success = await jetson_bridge.send_message({
        "type": "command",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "data": {
            "task_id": task_id,
            "action": "mode_switch",
            "target": body.mode,
            "arm": "auto",
            "params": {},
        },
    })

    # 3. 실연결 실패 시 mock 모드 아니면 FE 롤백 유도 (4xx)
    if not success:
        mock_arm = is_mock_mode() and (
            _os.getenv("MOCK_LEFT_ARM", "false").lower() == "true"
            or _os.getenv("MOCK_RIGHT_ARM", "false").lower() == "true"
        )
        if not mock_arm:
            new_history.status = "failed"
            new_history.error_message = "Failed to send mode_switch to Jetson"
            session.commit()
            logger.warning(f"❌ [/mode] Jetson 미연결 + mock 아님 — code:4001 반환")
            return {"code": 4001, "message": "Jetson connection error", "data": None}
        logger.info("⚠️ [/mode] Jetson 미연결이나 mock 모드라 캐시 갱신 후 진행")

    _current_mode = body.mode
    state_manager.update_state({"mode": body.mode})
    await broadcast(json.dumps({
        "type": "mode_change",
        "data": {"mode": body.mode}
    }))

    # 1호기 MODE_STATE 동기화 — FE 클릭 경로에서 vision_to_server.py focus 가드 통과용.
    from app.core.outbound import jetson_one
    await jetson_one.push_mode_change(body.mode)

    # focus 모드 전환 시 세션 카운트 초기화 후 FE에 알림
    if body.mode == "focus":
        from app.api.posture import reset_session_counts
        reset_session_counts()
        await broadcast(json.dumps({
            "type": "session_stats",
            "data": {"turtleNeckCount": 0, "drowsyCount": 0},
        }))

    return {"code": 0, "message": "ok", "data": {"mode": _current_mode}}