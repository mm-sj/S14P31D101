from fastapi import APIRouter, Request, UploadFile, File
from fastapi.responses import StreamingResponse
from app.core.vision_manager import vision_manager

router = APIRouter(prefix="/api/vision", tags=["vision"])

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
    """
    if camera_id not in ["top", "front", "arm-left", "arm-right"]:
        return {"error": "Invalid camera_id"}
        
    contents = await file.read()
    vision_manager.update_frame(camera_id, contents)
    return {"status": "ok"}
