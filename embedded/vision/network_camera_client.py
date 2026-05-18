"""원격 머신의 camera_daemon WebSocket 출력을 받는 클라이언트.

1호기가 2호기의 D456 프레임을 받기 위해 사용. 같은 머신이면 `camera_client.py`
(SHM) 가 더 효율적이지만, 머신을 가로지르는 경우(예: YOLO 를 1호기로 옮긴
경우) 이 클라이언트가 필요.

프로토콜: 2호기 camera_daemon WebSocket
    색상: ws://<2호기 IP>:<ws_port>/camera/<id>
          메시지: [4-byte big-endian length][JPEG bytes]
    depth: ws://<2호기 IP>:<ws_port>/camera/<id>_depth
          첫 메시지: JSON intrinsics {"type":"intrinsics", "fx":..., ...}
          이후 메시지: [4-byte big-endian length][raw Z16 bytes (H×W×uint16)]

RealsenseCamera 호환 인터페이스 제공 (start/stop/read/read_new/width/height).
"""
from __future__ import annotations

import asyncio
import json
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


# ---------------------------------------------------------------------------
# Depth 전용 클라이언트
# ---------------------------------------------------------------------------

class FakeDepthFrame:
    """raw Z16 numpy 배열을 pyrealsense2 depth_frame 인터페이스처럼 감싸는 래퍼.

    YoloDetector._get_stable_distance 가 get_width/get_height/get_distance 를 호출하므로
    해당 메서드만 구현.
    """

    def __init__(self, depth_raw: np.ndarray, depth_scale: float) -> None:
        self._data = depth_raw   # H × W, dtype=uint16
        self._scale = depth_scale

    def get_width(self) -> int:
        return self._data.shape[1]

    def get_height(self) -> int:
        return self._data.shape[0]

    def get_distance(self, x: int, y: int) -> float:
        h, w = self._data.shape
        if 0 <= y < h and 0 <= x < w:
            return float(self._data[y, x]) * self._scale
        return 0.0


class NetworkDepthClient:
    """2호기 camera_daemon 의 /camera/{id}_depth WS 에 연결해 depth 프레임 수신.

    연결 직후 서버가 intrinsics JSON 을 보내고, 이후 raw Z16 프레임을 전송.
    상위 코드는 read_new_depth() 로 FakeDepthFrame 획득, rs_intrinsics 로
    pyrealsense2 호환 intrinsics 객체 획득.
    """

    def __init__(
        self,
        camera_id: str,
        host: str = _DEFAULT_HOST,
        port: int = _DEFAULT_PORT,
    ) -> None:
        self._camera_id = camera_id
        self._uri = f"ws://{host}:{port}/camera/{camera_id}_depth"

        self._latest_depth: Optional[np.ndarray] = None
        self._depth_scale: float = 0.001
        self._intrinsics_dict: Optional[dict] = None
        self._rs_intrinsics = None  # rs.intrinsics() 또는 None

        self._frame_lock = threading.Lock()
        self._new_frame_event = threading.Event()
        self._running = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._width = 0
        self._height = 0

    def start(self) -> None:
        if self._running.is_set():
            return
        self._running.set()
        self._thread = threading.Thread(
            target=self._run, name=f"net-depth-{self._camera_id}", daemon=True
        )
        self._thread.start()
        logger.info("[%s] NetworkDepthClient 시작 → %s", self._camera_id, self._uri)
        self._new_frame_event.wait(timeout=5.0)

    def stop(self) -> None:
        self._running.clear()
        if self._thread is not None:
            self._thread.join(timeout=3.0)

    @property
    def rs_intrinsics(self):
        """pyrealsense2 intrinsics 객체. intrinsics 수신 전엔 None."""
        return self._rs_intrinsics

    def read_new_depth(self, timeout_s: float = 1.0) -> Optional[FakeDepthFrame]:
        """새 depth 프레임 도착까지 대기 후 FakeDepthFrame 반환."""
        self._new_frame_event.clear()
        if not self._new_frame_event.wait(timeout=timeout_s):
            return None
        with self._frame_lock:
            raw = self._latest_depth
            scale = self._depth_scale
        if raw is None:
            return None
        return FakeDepthFrame(raw.copy(), scale)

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
                    max_size=4 * 1024 * 1024,
                ) as ws:
                    logger.info("[%s] depth WS 연결 성공", self._camera_id)
                    await self._recv_loop(ws)
            except (ConnectionRefusedError, OSError, asyncio.TimeoutError) as e:
                logger.warning("[%s] depth WS 연결 실패: %s — %.1fs 후 재시도", self._camera_id, e, RETRY_DELAY_S)
            except Exception as e:
                logger.warning("[%s] depth WS 예외: %s", self._camera_id, e)
            finally:
                if self._running.is_set():
                    await asyncio.sleep(RETRY_DELAY_S)

    async def _recv_loop(self, ws) -> None:
        async for msg in ws:
            if not self._running.is_set():
                return

            # 첫 text 메시지 = intrinsics JSON
            if isinstance(msg, str):
                try:
                    data = json.loads(msg)
                    if data.get("type") == "intrinsics":
                        self._intrinsics_dict = data
                        self._depth_scale = float(data.get("depth_scale", 0.001))
                        self._width = int(data.get("width", 640))
                        self._height = int(data.get("height", 480))
                        self._rs_intrinsics = self._make_rs_intrinsics(data)
                        logger.info("[%s] depth intrinsics 수신: fx=%.2f fy=%.2f ppx=%.2f ppy=%.2f scale=%.6f",
                                    self._camera_id, data.get("fx"), data.get("fy"),
                                    data.get("ppx"), data.get("ppy"), self._depth_scale)
                except Exception as e:
                    logger.warning("[%s] intrinsics 파싱 실패: %s", self._camera_id, e)
                continue

            # binary = raw Z16 프레임
            if len(msg) < 4:
                continue
            length = struct.unpack(">I", msg[:4])[0]
            raw_bytes = msg[4:4 + length]
            if len(raw_bytes) != length:
                continue

            h = self._height or 480
            w = self._width or 640
            try:
                depth_raw = np.frombuffer(raw_bytes, dtype=np.uint16).reshape(h, w)
            except ValueError:
                continue

            with self._frame_lock:
                self._latest_depth = depth_raw
            self._new_frame_event.set()

    @staticmethod
    def _make_rs_intrinsics(data: dict):
        """intrinsics dict → pyrealsense2 intrinsics 객체. pyrealsense2 없으면 None."""
        try:
            import pyrealsense2 as rs
            intr = rs.intrinsics()
            intr.width = int(data["width"])
            intr.height = int(data["height"])
            intr.fx = float(data["fx"])
            intr.fy = float(data["fy"])
            intr.ppx = float(data["ppx"])
            intr.ppy = float(data["ppy"])
            intr.model = rs.distortion.none
            intr.coeffs = [0.0, 0.0, 0.0, 0.0, 0.0]
            return intr
        except Exception:
            return None
