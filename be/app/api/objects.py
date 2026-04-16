from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, select
from app.core.database import get_session
from app.core.models import Object, ObjectCreate, ObjectUpdate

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