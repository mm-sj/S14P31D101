import logging

from fastapi import APIRouter, Request, UploadFile, File
from fastapi.responses import StreamingResponse
from app.core.vision_manager import vision_manager
from app.core.jetson_bridge import broadcast_to_fe

router = APIRouter(prefix="/api/vision", tags=["vision"])
logger = logging.getLogger(__name__)

# camera_id별 사람용 라벨 — FE SystemLog에 표시
_CAMERA_LABEL = {
    "top": "Top 카메라 (D456)",
    "front": "Front 카메라 (D405)",
    "arm-left": "Left Wrist 카메라",
    "arm-right": "Right Wrist 카메라",
}
# 첫 프레임 도달 시 1회만 로그 발송하기 위한 추적
_seen_cameras: set[str] = set()


def get_connected_camera_labels() -> list[str]:
    """현재까지 한 번이라도 frame 이 들어온 카메라들의 사람용 라벨 목록.

    FE 가 새로 WS 연결할 때 SystemLog 를 다시 그릴 수 있도록 ws.py 에서 사용.
    _seen_cameras 에 들어있는 순서를 보존하기 위해 _CAMERA_LABEL 키 순서로 정렬.
    """
    return [_CAMERA_LABEL[cid] for cid in _CAMERA_LABEL if cid in _seen_cameras]


@router.get("/stream/{camera_id}")
async def stream_camera(camera_id: str):
    """
    MJPEG 스트리밍 엔드포인트.
    FE는 <img src="/api/vision/stream/top" /> 형태로 사용함.
    """
    if camera_id not in ["top", "front", "arm-left", "arm-right"]:
        return {"error": "Invalid camera_id"}

    return StreamingResponse(
        vision_manager.get_frame_generator(camera_id),
        media_type="multipart/x-mixed-replace; boundary=frame"
    )

@router.post("/upload/{camera_id}")
async def upload_frame(camera_id: str, file: UploadFile = File(...)):
    """
    1호기/2호기 제슨이 실시간 촬영 프레임을 서버로 업로드할 때 사용.
    각 camera_id의 첫 프레임이 도달한 순간 FE SystemLog로 "연결됨" 알림 1회 발송.
    """
    if camera_id not in ["top", "front", "arm-left", "arm-right"]:
        return {"error": "Invalid camera_id"}

    contents = await file.read()
    vision_manager.update_frame(camera_id, contents)

    if camera_id not in _seen_cameras:
        _seen_cameras.add(camera_id)
        label = _CAMERA_LABEL.get(camera_id, camera_id)
        try:
            await broadcast_to_fe({
                "type": "log",
                "data": {"level": "info", "message": f"📷 {label} 연결됨"}
            })
        except Exception as e:
            logger.debug("camera connect log broadcast 실패 (%s): %s", camera_id, e)

    return {"status": "ok"}
