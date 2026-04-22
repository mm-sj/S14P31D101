"""일반 USB 웹캠 래퍼.

RealsenseCamera와 동일한 start()/read()/stop() 패턴.
depth가 없으므로 read()는 BGR 이미지 한 장만 반환합니다.
"""

from __future__ import annotations

import cv2
import numpy as np


class WebcamCamera:
    def __init__(
        self,
        index: int = 0,
        width: int = 640,
        height: int = 480,
        fps: int = 30,
        drop_frames: int = 0,
    ) -> None:
        """
        drop_frames: read() 시 이 수만큼 grab()으로 버린 뒤 최신 프레임만 디코딩.
        저속 처리(5~10fps) + 고속 웹캠(30fps) 조합에서 stale frame 방지용.
        """
        self._index = index
        self._req_width = width
        self._req_height = height
        self._req_fps = fps
        self._drop_frames = max(drop_frames, 0)
        self._cap: cv2.VideoCapture | None = None

    def start(self) -> None:
        cap = cv2.VideoCapture(self._index, cv2.CAP_DSHOW)  # Windows DirectShow가 열기 빠름
        if not cap.isOpened():
            cap.release()
            cap = cv2.VideoCapture(self._index)
        if not cap.isOpened():
            raise RuntimeError(f"웹캠 인덱스 {self._index} 열기 실패")

        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self._req_width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self._req_height)
        cap.set(cv2.CAP_PROP_FPS, self._req_fps)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)  # 백엔드가 지원하면 적용됨 (best-effort)
        self._cap = cap

    def stop(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None

    def read(self) -> np.ndarray | None:
        """최신 BGR 프레임 반환. drop_frames 만큼 버퍼를 비우고 디코딩."""
        if self._cap is None:
            raise RuntimeError("start() 호출 후 read() 하세요")
        for _ in range(self._drop_frames):
            self._cap.grab()
        ok, frame = self._cap.read()
        if not ok or frame is None:
            return None
        return frame

    @property
    def width(self) -> int:
        if self._cap is None:
            return self._req_width
        return int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH))

    @property
    def height(self) -> int:
        if self._cap is None:
            return self._req_height
        return int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    @property
    def fps(self) -> float:
        if self._cap is None:
            return float(self._req_fps)
        return self._cap.get(cv2.CAP_PROP_FPS)
