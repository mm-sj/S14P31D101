"""원격 머신의 camera_daemon WebSocket 출력을 받는 클라이언트.

1호기가 2호기의 D456 프레임을 받기 위해 사용. 같은 머신이면 `camera_client.py`
(SHM) 가 더 효율적이지만, 머신을 가로지르는 경우(예: YOLO 를 1호기로 옮긴
경우) 이 클라이언트가 필요.

프로토콜: 2호기 camera_daemon WebSocket
    URL    : ws://<2호기 IP>:<ws_port>/camera/<id>
    프레임 : [4-byte big-endian length][JPEG bytes]

RealsenseCamera 호환 인터페이스 제공 (start/stop/read/read_new/width/height).
"""
from __future__ import annotations

import asyncio
import logging
import os
import struct
import threading
import time
from typing import Optional, Tuple

import cv2
import numpy as np
import websockets

logger = logging.getLogger("network_camera_client")

_DEFAULT_HOST = os.getenv("CAMERA_DAEMON_REMOTE_HOST", "192.168.100.230")  # 2호기 IP
_DEFAULT_PORT = int(os.getenv("CAMERA_DAEMON_REMOTE_PORT", "8001"))

CONNECT_TIMEOUT_S = 3.0
RETRY_DELAY_S = 2.0
_MAX_FRAME_BYTES = 16 * 1024 * 1024


class NetworkCameraClient:
    """2호기 camera_daemon 의 /camera/<id> WS 에 연결해 JPEG 프레임 수신.

    백그라운드 asyncio 스레드가 메시지를 받아 latest_frame 갱신.
    상위 코드는 read() / read_new() 로 numpy 프레임 획득.
    """

    def __init__(
        self,
        camera_id: str,
        host: str = _DEFAULT_HOST,
        port: int = _DEFAULT_PORT,
        new_frame_timeout_s: float = 1.0,
    ) -> None:
        self._camera_id = camera_id
        self._uri = f"ws://{host}:{port}/camera/{camera_id}"
        self._new_frame_timeout_s = new_frame_timeout_s

        self._latest_frame: Optional[np.ndarray] = None
        self._frame_lock = threading.Lock()
        self._new_frame_event = threading.Event()

        self._running = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._width: int = 0
        self._height: int = 0

    # ---------------------------------------------------------- RealsenseCamera 호환
    def start(self) -> None:
        if self._running.is_set():
            return
        self._running.set()
        self._thread = threading.Thread(
            target=self._run, name=f"network-cam-{self._camera_id}", daemon=True
        )
        self._thread.start()
        logger.info("[%s] NetworkCameraClient 시작 → %s", self._camera_id, self._uri)
        # 첫 프레임 도착 잠깐 대기 (best-effort)
        self._new_frame_event.wait(timeout=3.0)

    def stop(self) -> None:
        self._running.clear()
        if self._thread is not None:
            self._thread.join(timeout=3.0)

    def read(self) -> Optional[Tuple[np.ndarray, None, None]]:
        """RealsenseCamera.read() 호환 — latest 프레임 즉시 반환."""
        with self._frame_lock:
            frame = self._latest_frame
        if frame is None:
            return None
        return frame, None, None

    def read_new(self, timeout_s: Optional[float] = None) -> Optional[np.ndarray]:
        """새 프레임 도착까지 대기 후 반환."""
        if timeout_s is None:
            timeout_s = self._new_frame_timeout_s
        self._new_frame_event.clear()
        if not self._new_frame_event.wait(timeout=timeout_s):
            return None
        with self._frame_lock:
            return self._latest_frame

    def read_latest(self) -> Optional[np.ndarray]:
        with self._frame_lock:
            return self._latest_frame

    @property
    def depth_intrinsics(self):
        return None  # WS 전송에는 depth 없음

    @property
    def width(self) -> int:
        return self._width

    @property
    def height(self) -> int:
        return self._height

    # ---------------------------------------------------------- asyncio worker
    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._worker())
        finally:
            loop.close()

    async def _worker(self) -> None:
        while self._running.is_set():
            try:
                async with websockets.connect(
                    self._uri,
                    open_timeout=CONNECT_TIMEOUT_S,
                    ping_interval=20,
                    ping_timeout=20,
                    max_size=_MAX_FRAME_BYTES,
                ) as ws:
                    logger.info("[%s] WS 연결 성공: %s", self._camera_id, self._uri)
                    await self._recv_loop(ws)
            except (ConnectionRefusedError, OSError, asyncio.TimeoutError) as e:
                logger.warning(
                    "[%s] WS 연결 실패: %s — %.1fs 후 재시도",
                    self._camera_id, e, RETRY_DELAY_S,
                )
            except Exception as e:
                logger.warning("[%s] WS 예외: %s", self._camera_id, e)
            finally:
                # 정상 종료/예외 모두 동일하게 백오프 — graceful close 무한 루프 방지.
                if self._running.is_set():
                    await asyncio.sleep(RETRY_DELAY_S)

    async def _recv_loop(self, ws) -> None:
        async for msg in ws:
            if not self._running.is_set():
                return
            if not isinstance(msg, bytes):
                continue
            if len(msg) < 4:
                continue
            length = struct.unpack(">I", msg[:4])[0]
            if length == 0 or length > _MAX_FRAME_BYTES:
                logger.warning("[%s] 비정상 프레임 길이 %d — 연결 종료", self._camera_id, length)
                return
            jpeg_bytes = msg[4:4 + length]
            if len(jpeg_bytes) != length:
                # 메시지 경계가 안 맞음 (drop)
                continue

            frame = cv2.imdecode(np.frombuffer(jpeg_bytes, np.uint8), cv2.IMREAD_COLOR)
            if frame is None:
                continue

            with self._frame_lock:
                self._latest_frame = frame
                self._height, self._width = frame.shape[:2]
            self._new_frame_event.set()
