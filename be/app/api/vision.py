import asyncio
import logging
import time

from fastapi import APIRouter, Request, UploadFile, File
from fastapi.responses import StreamingResponse
from app.core.vision_manager import vision_manager
from app.core.jetson_bridge import broadcast_to_fe, LATEST_PERCEPTION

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


# liveness watchdog 임계값 — 마지막 frame 도달 후 이 시간(초)을 넘으면 끊김으로 간주.
# vision_to_server / wrist_to_server 의 송출 주기는 5fps(0.2초) 기준이라
# 3초면 jitter/일시 지연은 흡수하고 실제 죽음은 빠르게 잡음.
_LIVENESS_TIMEOUT_SEC = 3.0
_LIVENESS_CHECK_INTERVAL_SEC = 1.0


async def camera_liveness_watchdog():
    """주기적으로 카메라별 마지막 frame 시각을 확인해 끊김 발생 시 SystemLog 발송.

    - alive → dead 전이 시 "📷 ... 연결 끊김" broadcast + _seen_cameras 에서 제거
      (제거하면 다음 frame 재도달 시 기존 첫-frame 로직이 자동으로 "연결됨" 발송)
    - 한 번도 frame 을 받지 못한 카메라는 검사 대상 아님 (last_frame_time == 0.0)
    """
    while True:
        try:
            now = time.monotonic()
            for camera_id in list(_seen_cameras):
                last = vision_manager.last_frame_time.get(camera_id, 0.0)
                if last == 0.0:
                    continue
                if now - last > _LIVENESS_TIMEOUT_SEC:
                    label = _CAMERA_LABEL.get(camera_id, camera_id)
                    _seen_cameras.discard(camera_id)
                    vision_manager.mark_disconnected(camera_id)
                    try:
                        await broadcast_to_fe({
                            "type": "log",
                            "data": {"level": "warn", "message": f"📷 {label} 연결 끊김"},
                        })
                    except Exception as e:
                        logger.debug("camera disconnect log broadcast 실패 (%s): %s", camera_id, e)
        except Exception as e:
            logger.debug("liveness watchdog 루프 에러: %s", e)
        await asyncio.sleep(_LIVENESS_CHECK_INTERVAL_SEC)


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


@router.get("/perception")
def get_perception():
    """2호기 YOLO 최신 감지 결과 반환. 1호기 LLM context 주입용."""
    from app.core import jetson_bridge as jb
    objects = jb.LATEST_PERCEPTION.get("objects", [])
    return {"objects": objects}
