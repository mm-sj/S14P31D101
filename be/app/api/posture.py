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

_current_posture: Optional[PostureData] = None
_last_update_time: Optional[datetime] = None
_last_status: str = "normal"

@router.post("/update")
async def update_posture(data: PostureData, session: Session = Depends(get_session)):
    global _current_posture, _last_update_time, _last_status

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
        calibrated=data.calibrated
    )
    session.add(record)
    session.commit()

    # 상태 변경 시 WS 브로드캐스트
    if data.main_status != _last_status:
        _last_status = data.main_status
        await broadcast(json.dumps({
            "type": "posture",
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "data": data.dict()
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
