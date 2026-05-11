import asyncio
import time
from typing import Dict

# NO SIGNAL 대체용 최소 JPEG (1x1 검정 픽셀, cv2 없이 동작)
_NO_SIGNAL_JPEG = bytes([
    0xFF, 0xD8, 0xFF, 0xE0, 0x00, 0x10, 0x4A, 0x46, 0x49, 0x46, 0x00, 0x01,
    0x01, 0x00, 0x00, 0x01, 0x00, 0x01, 0x00, 0x00, 0xFF, 0xDB, 0x00, 0x43,
    0x00, 0x08, 0x06, 0x06, 0x07, 0x06, 0x05, 0x08, 0x07, 0x07, 0x07, 0x09,
    0x09, 0x08, 0x0A, 0x0C, 0x14, 0x0D, 0x0C, 0x0B, 0x0B, 0x0C, 0x19, 0x12,
    0x13, 0x0F, 0x14, 0x1D, 0x1A, 0x1F, 0x1E, 0x1D, 0x1A, 0x1C, 0x1C, 0x20,
    0x24, 0x2E, 0x27, 0x20, 0x22, 0x2C, 0x23, 0x1C, 0x1C, 0x28, 0x37, 0x29,
    0x2C, 0x30, 0x31, 0x34, 0x34, 0x34, 0x1F, 0x27, 0x39, 0x3D, 0x38, 0x32,
    0x3C, 0x2E, 0x33, 0x34, 0x32, 0xFF, 0xC0, 0x00, 0x0B, 0x08, 0x00, 0x01,
    0x00, 0x01, 0x01, 0x01, 0x11, 0x00, 0xFF, 0xC4, 0x00, 0x1F, 0x00, 0x00,
    0x01, 0x05, 0x01, 0x01, 0x01, 0x01, 0x01, 0x01, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08,
    0x09, 0x0A, 0x0B, 0xFF, 0xC4, 0x00, 0x14, 0x10, 0x01, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0xFF, 0xDA, 0x00, 0x08, 0x01, 0x01, 0x00, 0x00, 0x3F, 0x00, 0x7F,
    0xFF, 0xD9
])


class VisionManager:
    """
    4개 채널(top, front, arm-left, arm-right)의 최신 프레임을 관리하는 싱글톤.
    각 젯슨에서 보내온 JPEG 데이터를 보관하고, MJPEG 스트림으로 내보냄.
    """
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(VisionManager, cls).__new__(cls)
            cls._instance._initialize()
        return cls._instance

    def _initialize(self):
        self.frames: Dict[str, bytes] = {
            "top": b"",
            "front": b"",
            "arm-left": b"",
            "arm-right": b""
        }
        self.events: Dict[str, asyncio.Event] = {
            "top": asyncio.Event(),
            "front": asyncio.Event(),
            "arm-left": asyncio.Event(),
            "arm-right": asyncio.Event()
        }
        # liveness watchdog — 카메라 별 마지막 frame 도달 시각 (monotonic).
        # 0.0 = 아직 한 번도 받은 적 없음.
        self.last_frame_time: Dict[str, float] = {
            "top": 0.0,
            "front": 0.0,
            "arm-left": 0.0,
            "arm-right": 0.0,
        }

    def update_frame(self, camera_id: str, frame_bytes: bytes):
        if camera_id in self.frames:
            self.frames[camera_id] = frame_bytes
            self.last_frame_time[camera_id] = time.monotonic()
            self.events[camera_id].set()
            self.events[camera_id].clear()

    def mark_disconnected(self, camera_id: str):
        """워치독이 끊김을 감지했을 때 호출 — 즉시 NO_SIGNAL 로 전환해 FE 화면을 검정으로 떨어뜨림.

        last_frame_time=0.0 으로 되돌려 워치독이 같은 카메라에 재발송하지 않게 함.
        다음 update_frame() 호출 시 정상 시각으로 복귀.
        """
        if camera_id in self.frames:
            self.frames[camera_id] = _NO_SIGNAL_JPEG
            self.last_frame_time[camera_id] = 0.0
            self.events[camera_id].set()
            self.events[camera_id].clear()

    def get_latest_frame(self, camera_id: str) -> bytes:
        return self.frames.get(camera_id, b"")

    async def get_frame_generator(self, camera_id: str):
        """MJPEG 스트리밍을 위한 제너레이터.

        timeout 시 회색을 매번 끼워넣으면 송신 측 jitter 만으로도 영상이 깜빡임.
        한 번이라도 실제 frame 을 받은 카메라라면 마지막 frame 을 유지하고,
        아직 한 번도 못 받은 카메라에 한해서만 NO_SIGNAL placeholder 를 송출.
        """
        while True:
            try:
                await asyncio.wait_for(self.events[camera_id].wait(), timeout=0.5)
                frame = self.frames[camera_id]
            except asyncio.TimeoutError:
                # 직전 실제 frame 이 있으면 그대로 유지, 없으면 NO_SIGNAL
                frame = self.frames[camera_id] or _NO_SIGNAL_JPEG

            if not frame:
                continue

            yield (b'--frame\r\n'
                   b'Content-Type: image/jpeg\r\n\r\n' + frame + b'\r\n')


# 싱글톤 인스턴스
vision_manager = VisionManager()
