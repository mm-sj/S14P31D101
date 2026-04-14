from fastapi import APIRouter

router = APIRouter()

_e_stop_active = False


def is_e_stop_active() -> bool:
    return _e_stop_active


@router.post("/api/e-stop")
def e_stop():
    global _e_stop_active
    _e_stop_active = True
    return {"status": "stopped", "e_stop": True}


@router.post("/api/e-stop/resume")
def e_stop_resume():
    global _e_stop_active
    _e_stop_active = False
    return {"status": "resumed", "e_stop": False}