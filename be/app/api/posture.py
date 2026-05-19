import json
from datetime import datetime, timezone
from typing import Optional
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlmodel import Session
from app.core.database import get_session
from app.core.models import PostureHistory
from app.api.ws import broadcast

router = APIRouter(prefix="/api/posture", tags=["posture"])

class PostureData(BaseModel):
    timestamp: str
    main_status: str
    main_mode: str
    pitch_deg: Optional[float] = None
    cva_mp_mean_deg: Optional[float] = None
    lean_deg: Optional[float] = None
    delta_pitch: Optional[float] = None
    delta_cva: Optional[float] = None
    calibrated: bool = False
    is_drowsy: Optional[bool] = None
    ear_value: Optional[float] = None

_current_posture: Optional[PostureData] = None
_last_update_time: Optional[datetime] = None
_last_status: str = "normal"
_drowsy_start: Optional[datetime] = None

_session_turtle_count: int = 0
_session_drowsy_count: int = 0


def reset_session_counts():
    global _session_turtle_count, _session_drowsy_count, _drowsy_start
    _session_turtle_count = 0
    _session_drowsy_count = 0
    _drowsy_start = None

@router.post("/update")
async def update_posture(data: PostureData, session: Session = Depends(get_session)):
    global _current_posture, _last_update_time, _last_status, _drowsy_start
    global _session_turtle_count, _session_drowsy_count

    _current_posture = data
    _last_update_time = datetime.utcnow()

    # DB에 저장 (히스토리용)
    record = PostureHistory(
        main_status=data.main_status,
        main_mode=data.main_mode,
        pitch_deg=data.pitch_deg,
        cva_mp_mean_deg=data.cva_mp_mean_deg,
        lean_deg=data.lean_deg,
        delta_pitch=data.delta_pitch,
        delta_cva=data.delta_cva,
        calibrated=data.calibrated,
        is_drowsy=data.is_drowsy,
        ear_value=data.ear_value,
    )
    session.add(record)
    session.commit()

    # 거북목 세션 카운트 (상태 변화 시점에만 증가)
    stats_updated = False
    if data.main_status != _last_status:
        if data.main_status == "turtle_neck":
            _session_turtle_count += 1
            stats_updated = True
        _last_status = data.main_status

    # 자세 WS 브로드캐스트 — 매 호출마다 발신 (FE 차트 실시간 갱신).
    # FE PostureState 가 camelCase 이므로 명시적으로 키 변환해서 내보낸다
    # (drowsiness 블록과 동일 패턴). data.dict() 직출력은 FE setPosture 호출 자체를 막음.
    await broadcast(json.dumps({
        "type": "posture",
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "data": {
            "mainStatus": data.main_status,
            "mainMode": data.main_mode,
            "pitchDeg": data.pitch_deg,
            "cvaMpMeanDeg": data.cva_mp_mean_deg,
            "leanDeg": data.lean_deg,
            "deltaPitch": data.delta_pitch,
            "deltaCva": data.delta_cva,
            "calibrated": data.calibrated,
        },
    }))

    # 졸음 감지 WS 브로드캐스트 + 졸음 세션 카운트
    if data.is_drowsy is not None:
        now = datetime.utcnow()
        if data.is_drowsy:
            if _drowsy_start is None:
                _drowsy_start = now
                _session_drowsy_count += 1
                stats_updated = True
            closed_duration = round((now - _drowsy_start).total_seconds(), 2)
        else:
            _drowsy_start = None
            closed_duration = 0.0

        await broadcast(json.dumps({
            "type": "drowsiness",
            "data": {
                "isDrowsy": data.is_drowsy,
                "earValue": data.ear_value,
                "closedDuration": closed_duration,
            },
        }))

    # 세션 카운트 변경 시 FE에 브로드캐스트
    if stats_updated:
        await broadcast(json.dumps({
            "type": "session_stats",
            "data": {
                "turtleNeckCount": _session_turtle_count,
                "drowsyCount": _session_drowsy_count,
            },
        }))

    return {"code": 0, "message": "ok", "data": None}


@router.get("/current")
def get_current_posture():
    if not _current_posture:
        return {"code": 0, "message": "ok", "data": None}
    
    now = datetime.utcnow()
    stale = False
    if _last_update_time and (now - _last_update_time).total_seconds() > 3:
        stale = True

    response_data = _current_posture.dict()
    response_data["stale"] = stale

    return {"code": 0, "message": "ok", "data": response_data}
