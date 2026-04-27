import asyncio
import cv2
import numpy as np
from typing import Dict, Optional

class VisionManager:
    """
    4개 채널(top, front, arm-left, arm-right)의 최신 프레임을 관리하는 싱글톤.
    각 제슨에서 보내온 JPEG 데이터를 보관하고, MJPEG 스트림으로 내보냄.
    """
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(VisionManager, cls).__new__(cls)
            cls._instance._initialize()
        return cls._instance

    def _initialize(self):
        # 최신 프레임 저장소 (Bytes 형태의 JPEG 데이터)
        self.frames: Dict[str, bytes] = {
            "top": b"",
            "front": b"",
            "arm-left": b"",
            "arm-right": b""
        }
        # 채널별 프레임 수신 이벤트 (새 프레임이 왔을 때 스트리밍 루프에 알림)
        self.events: Dict[str, asyncio.Event] = {
            "top": asyncio.Event(),
            "front": asyncio.Event(),
            "arm-left": asyncio.Event(),
            "arm-right": asyncio.Event()
        }

    def update_frame(self, camera_id: str, frame_bytes: bytes):
        """특정 카메라의 프레임을 업데이트"""
        if camera_id in self.frames:
            self.frames[camera_id] = frame_bytes
            self.events[camera_id].set()
            self.events[camera_id].clear()

    def get_latest_frame(self, camera_id: str) -> bytes:
        """특정 카메라의 가장 최신 프레임 가져오기"""
        return self.frames.get(camera_id, b"")

    async def get_frame_generator(self, camera_id: str):
        """MJPEG 스트리밍을 위한 제너레이터 (진짜 영상 없으면 Mock 송출)"""
        while True:
            try:
                # 새 프레임이 올 때까지 최대 0.1초 대기
                await asyncio.wait_for(self.events[camera_id].wait(), timeout=0.1)
                frame = self.frames[camera_id]
            except asyncio.TimeoutError:
                # 0.1초 동안 데이터가 안 오면 가짜 프레임 생성
                frame = self.generate_mock_frame(camera_id.upper())
            
            if not frame:
                continue
                
            yield (b'--frame\r\n'
                   b'Content-Type: image/jpeg\r\n\r\n' + frame + b'\r\n')

    def generate_mock_frame(self, text: str) -> bytes:
        """카메라 연결이 없을 때 보여줄 가짜 프레임 생성"""
        img = np.zeros((480, 640, 3), np.uint8)
        # 배경에 텍스트 넣기
        cv2.putText(img, f"JABIS CAMERA: {text}", (50, 200), 
                    cv2.FONT_HERSHEY_SIMPLEX, 1, (100, 100, 100), 2)
        cv2.putText(img, "NO SIGNAL", (220, 260), 
                    cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 0, 255), 2)
        
        _, jpeg = cv2.imencode('.jpg', img)
        return jpeg.tobytes()

# 싱글톤 인스턴스
vision_manager = VisionManager()
