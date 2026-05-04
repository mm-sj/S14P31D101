from fastapi import APIRouter, Depends
import json
import uuid
from datetime import datetime, timezone
from sqlmodel import Session
from app.api.ws import broadcast
from app.core.database import get_session
from app.core.mock_generator import mock_gen
from app.api.robot import RobotCommand, CommandParams, post_command

router = APIRouter(prefix="/api/test", tags=["Test"])

@router.post("/trigger-pending")
async def trigger_pending():
    """웹소켓으로 가짜 action_pending 알림을 강제로 쏨 (FE 토스트 테스트용)"""
    mock_alert = mock_gen.get_mock_action_pending_payload()
    await broadcast(json.dumps(mock_alert))
    return {"message": "Mock action_pending broadcasted"}

@router.get("/mock-stt")
async def test_mock_stt(scenario: str, session: Session = Depends(get_session)):
    """FE 연동 테스트용 STT 가상 시나리오 트리거
    scenario='mode_focus' -> 자비스, 집중모드로 바꿔줘
    scenario='mode_outing' -> 자비스, 외출모드로!
    scenario='mode_movie' -> 자비스, 영화모드로!
    scenario='mode_game' -> 자비스, 게임모드로!
    scenario='posture_alert' -> 거북목 감지
    scenario='grasp_water' -> 자비스, 물병 집어줘
    scenario='stop' -> 멈춰! (대기 모드 전환)
    """
    result = mock_gen.create_mock_stt_command(scenario)
    
    if "error" in result:
        return result["error"]
        
    cmd = RobotCommand(
        action=result["command"]["action"],
        target=result["command"]["target"],
        arm=result["command"]["arm"],
        params=CommandParams(**result["command"]["params"])
    )
        
    return await post_command(cmd, session)
