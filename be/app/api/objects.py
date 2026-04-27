from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, select
from app.core.database import get_session
from app.core.models import Object, ObjectCreate, ObjectUpdate, ObjectModePosition
from app.core.jetson_bridge import LATEST_PERCEPTION

router = APIRouter(prefix="/api/objects", tags=["objects"])


@router.get("")
def get_objects(session: Session = Depends(get_session)):
    objects = session.exec(select(Object)).all()
    return {"code": 0, "message": "ok", "data": objects}


@router.post("")
def create_object(obj: ObjectCreate, session: Session = Depends(get_session)):
    db_obj = Object.model_validate(obj)
    session.add(db_obj)
    session.commit()
    session.refresh(db_obj)
    return {"code": 0, "message": "ok", "data": db_obj}


@router.put("/{object_id}")
def update_object(object_id: int, obj: ObjectUpdate, session: Session = Depends(get_session)):
    db_obj = session.get(Object, object_id)
    if not db_obj:
        raise HTTPException(status_code=404, detail="Object not found")
    obj_data = obj.model_dump(exclude_unset=True)
    for key, value in obj_data.items():
        setattr(db_obj, key, value)
    session.add(db_obj)
    session.commit()
    session.refresh(db_obj)
    return {"code": 0, "message": "ok", "data": db_obj}


@router.delete("/{object_id}")
def delete_object(object_id: int, session: Session = Depends(get_session)):
    db_obj = session.get(Object, object_id)
    if not db_obj:
        raise HTTPException(status_code=404, detail="Object not found")
    session.delete(db_obj)
    session.commit()
    return {"code": 0, "message": "ok", "data": None}

def execute_capture_logic(mode: str, session: Session) -> str:
    """내부적으로 캡처 로직을 수행하고 성공 메시지를 반환합니다."""
    if not LATEST_PERCEPTION or "objects" not in LATEST_PERCEPTION:
        raise ValueError("No perception data available")
        
    captured_count = 0
    
    for obj_data in LATEST_PERCEPTION["objects"]:
        name = obj_data.get("name")
        pos3d = obj_data.get("position_3d")
        if not name or not pos3d:
            continue
            
        # 1. DB에 등록된 물체인지 확인
        db_obj = session.exec(select(Object).where(Object.name == name)).first()
        if not db_obj:
            continue
            
        # 2. 해당 모드의 위치가 이미 있는지 확인
        db_pos = session.exec(select(ObjectModePosition).where(
            ObjectModePosition.object_id == db_obj.id,
            ObjectModePosition.mode == mode
        )).first()
        
        # 3. 없으면 생성, 있으면 덮어쓰기
        if db_pos:
            db_pos.home_x = pos3d["x"]
            db_pos.home_y = pos3d["y"]
            db_pos.home_z = pos3d["z"]
        else:
            db_pos = ObjectModePosition(
                object_id=db_obj.id,
                mode=mode,
                home_x=pos3d["x"],
                home_y=pos3d["y"],
                home_z=pos3d["z"]
            )
            session.add(db_pos)
            
        captured_count += 1
        
    session.commit()
    return f"'{mode}' 모드로 {captured_count}개의 물체 위치가 저장되었습니다."

@router.post("/capture/{mode}")
def capture_mode_positions(mode: str, session: Session = Depends(get_session)):
    """현재 카메라(1호기)에 찍힌 물체들의 좌표를 해당 모드의 위치로 일괄 저장"""
    try:
        message = execute_capture_logic(mode, session)
        return {"code": 0, "message": message}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))