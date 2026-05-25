"""다중 카메라 데몬 (SHM raw + WebSocket JPEG 듀얼 출력).

같은 머신 내 소비자에는 shared memory 로 raw numpy 프레임을 노출하고
(ACT 학습 도메인과 동일), 다른 머신에서 접속하는 클라이언트에는 WebSocket 으로
JPEG 압축된 프레임을 송출한다.

설계:
    [Camera Hardware]
        └─→ capture thread → SharedMemoryWriter   (raw, /dev/shm/camera_<id>)
                                  ↓ (별도 asyncio task 가 SHM 폴링)
                              SharedMemoryReader → JPEG encode → WS broadcast
                              (`expose_ws: true` 인 카메라만)

캡처 스레드와 WS 송신이 분리되어 있어서:
    1) 클라이언트가 느려도 캡처/SHM 에는 영향 없음
    2) WS 클라이언트 없을 땐 JPEG 인코딩 안 함 (CPU 절약)

소켓: /dev/shm/camera_<id>   (로컬용)
WS:   ws://0.0.0.0:<ws_port>/camera/<id>   (원격용, 기본 8001)

실행:
    uv run python -m vision.camera_daemon --config config/cameras_jetson_two.yaml
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import signal
import struct
import sys
import threading
import time
from pathlib import Path
from typing import Optional

import cv2
import json
import numpy as np
import websockets
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from vision.camera_sources import CameraSource, make_source  # noqa: E402
from vision.shm_transport import SharedMemoryReader, SharedMemoryWriter  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("camera_daemon")

DEFAULT_WS_PORT = int(os.getenv("CAMERA_DAEMON_WS_PORT", "8001"))
DEFAULT_JPEG_QUALITY = int(os.getenv("CAMERA_DAEMON_JPEG_QUALITY", "90"))


# ---------------------------------------------------------------------------
# Per-camera capture (SHM writer)
# ---------------------------------------------------------------------------

class _CameraInstance:
    """단일 카메라 캡처 + SHM 쓰기 (별도 스레드)."""

    def __init__(self, source: CameraSource, shm_writer: SharedMemoryWriter) -> None:
        self._source = source
        self._shm_writer = shm_writer
        self._running = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._shape_warned = False

    @property
    def camera_id(self) -> str:
        return self._source.camera_id

    def start(self) -> None:
        self._running.set()
        self._thread = threading.Thread(
            target=self._capture_loop,
            name=f"camera-{self.camera_id}-capture",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._running.clear()

    def _capture_loop(self) -> None:
        cam_id = self.camera_id
        try:
            self._source.open()
        except Exception:
            logger.exception("[%s] 카메라 open 실패 — 캡처 종료", cam_id)
            return

        frame_count = 0
        last_log = time.monotonic()
        _min_interval = 1.0 / max(1, self._source.fps)
        _last_frame_t = time.monotonic()

        try:
            while self._running.is_set():
                frame = self._source.read()
                if frame is None:
                    time.sleep(0.005)  # busy-wait 방지 (카메라 일시 실패 시 spin 차단)
                    continue

                try:
                    self._shm_writer.write(frame)
                except ValueError as e:
                    if not self._shape_warned:
                        logger.warning("[%s] frame shape mismatch: %s", cam_id, e)
                        self._shape_warned = True
                    continue

                frame_count += 1
                now = time.monotonic()

                # fps throttle: 하드웨어 fps 초과 방지
                elapsed = now - _last_frame_t
                if elapsed < _min_interval:
                    time.sleep(_min_interval - elapsed)
                _last_frame_t = time.monotonic()

                if now - last_log >= 5.0:
                    logger.info("[%s] 캡처 %.1f fps", cam_id, frame_count / (now - last_log))
                    frame_count = 0
                    last_log = now
        except Exception:
            logger.exception("[%s] 캡처 루프 중단", cam_id)
        finally:
            try:
                self._source.close()
            except Exception:
                pass
            try:
                self._shm_writer.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Top-level daemon — N개 캡처 인스턴스 + 선택적 WS 서버
# ---------------------------------------------------------------------------

class CameraDaemon:
    """다중 카메라 SHM writer + WS broadcaster.

    Config 의 expose_ws: true 인 카메라만 WebSocket 으로도 노출.
    """

    def __init__(
        self,
        configs: list[dict],
        ws_port: int = DEFAULT_WS_PORT,
        jpeg_quality: int = DEFAULT_JPEG_QUALITY,
    ) -> None:
        self._ws_port = ws_port
        self._jpeg_quality = jpeg_quality

        self._instances: list[_CameraInstance] = []
        self._ws_cameras: list[str] = []  # WS 노출 카메라 ID 목록
        self._ws_clients: dict[str, set] = {}  # camera_id → set of WebSocket
        # depth WS: camera_id → set of WebSocket (expose_depth_ws: true 인 카메라)
        self._depth_ws_clients: dict[str, set] = {}
        # camera_id → intrinsics dict (depth stream 활성화된 카메라)
        self._depth_intrinsics: dict[str, dict] = {}

        for cfg in configs:
            cam_id = cfg["id"]
            h = int(cfg.get("height", 480))
            w = int(cfg.get("width", 640))
            source = make_source(cfg)
            shm_writer = SharedMemoryWriter(
                camera_id=cam_id,
                height=h,
                width=w,
                channels=int(cfg.get("channels", 3)),
            )
            self._instances.append(_CameraInstance(source, shm_writer))

            if cfg.get("expose_ws", False):
                self._ws_cameras.append(cam_id)
                self._ws_clients[cam_id] = set()

            if cfg.get("expose_depth_ws", False):
                depth_shm = SharedMemoryWriter(
                    camera_id=f"{cam_id}_depth",
                    height=h, width=w, channels=1,
                    dtype=np.uint16,
                )
                source.set_depth_callback(depth_shm.write)
                self._depth_ws_clients[cam_id] = set()
                # intrinsics는 open() 후에 채워짐 — _run_async 에서 참조
                self._depth_intrinsics[cam_id] = {}

        self._running = threading.Event()

    # ---------------------------------------------------------- lifecycle
    def start(self) -> None:
        self._running.set()

        # 캡처 스레드 시작 (모든 카메라)
        for instance in self._instances:
            instance.start()

        logger.info("카메라 데몬 시작 (총 %d 카메라, WS 노출 %d 카메라, port=%d)",
                    len(self._instances), len(self._ws_cameras), self._ws_port)

        if self._ws_cameras:
            # asyncio 메인 루프 — WS 서버 + broadcast tasks
            asyncio.run(self._run_async())
        else:
            # WS 노출 없으면 단순 대기
            try:
                while self._running.is_set():
                    time.sleep(1.0)
            except KeyboardInterrupt:
                pass
            self.stop()

    def stop(self) -> None:
        if not self._running.is_set():
            return
        logger.info("카메라 데몬 종료 중...")
        self._running.clear()
        for instance in self._instances:
            instance.stop()

    # ---------------------------------------------------------- asyncio
    async def _run_async(self) -> None:
        # SHM writer 가 데이터 채울 시간 잠깐 대기 (reader 가 빈 SHM 에 접근하면 실패할 수 있음)
        await asyncio.sleep(0.3)

        # depth intrinsics 수집 (capture thread 가 open() 완료한 후)
        for cam_id in list(self._depth_ws_clients.keys()):
            for inst in self._instances:
                if inst.camera_id == cam_id and hasattr(inst._source, "depth_intrinsics_dict"):
                    intr = inst._source.depth_intrinsics_dict
                    if intr:
                        self._depth_intrinsics[cam_id] = intr

        # 각 WS 카메라마다 broadcast task 시작
        broadcast_tasks = [
            asyncio.create_task(self._broadcast_loop(cam_id), name=f"broadcast-{cam_id}")
            for cam_id in self._ws_cameras
        ]
        broadcast_tasks += [
            asyncio.create_task(self._broadcast_depth_loop(cam_id), name=f"broadcast-depth-{cam_id}")
            for cam_id in self._depth_ws_clients
        ]

        # WS 서버 (path 기반 라우팅)
        async with websockets.serve(
            self._ws_handler, "0.0.0.0", self._ws_port,
            # ping 자동: 클라이언트 끊김 빠르게 감지
            ping_interval=20, ping_timeout=20,
        ):
            logger.info("WebSocket 서버 리스닝: ws://0.0.0.0:%d/camera/{id}", self._ws_port)
            try:
                while self._running.is_set():
                    await asyncio.sleep(1.0)
            except asyncio.CancelledError:
                pass

        for task in broadcast_tasks:
            task.cancel()
        await asyncio.gather(*broadcast_tasks, return_exceptions=True)
        self.stop()

    async def _ws_handler(self, websocket, path: Optional[str] = None) -> None:
        # websockets >= 11 은 path 인자를 안 받음 — websocket.request.path 로 접근.
        if path is None:
            try:
                path = websocket.request.path
            except AttributeError:
                path = "/"

        # /camera/<id> 라우팅
        parts = path.strip("/").split("/")
        if len(parts) != 2 or parts[0] != "camera":
            logger.warning("[ws] invalid path: %s", path)
            await websocket.close(1003, "invalid path; use /camera/{id}")
            return

        cam_id = parts[1]

        # /camera/{id}_depth → depth raw 스트림
        if cam_id.endswith("_depth"):
            base_id = cam_id[:-len("_depth")]
            if base_id not in self._depth_ws_clients:
                logger.warning("[ws] unknown depth camera: %s", base_id)
                await websocket.close(1003, f"unknown depth camera: {base_id}")
                return
            self._depth_ws_clients[base_id].add(websocket)
            logger.info("[ws] %s depth 클라이언트 연결 (총 %d)", base_id, len(self._depth_ws_clients[base_id]))
            # 연결 즉시 intrinsics 전송
            intr = self._depth_intrinsics.get(base_id)
            if intr:
                try:
                    await websocket.send(json.dumps({"type": "intrinsics", **intr}))
                except Exception:
                    pass
            try:
                await websocket.wait_closed()
            finally:
                self._depth_ws_clients[base_id].discard(websocket)
                logger.info("[ws] %s depth 클라이언트 해제", base_id)
            return

        if cam_id not in self._ws_clients:
            logger.warning("[ws] unknown camera: %s", cam_id)
            await websocket.close(1003, f"unknown camera: {cam_id}")
            return

        self._ws_clients[cam_id].add(websocket)
        logger.info("[ws] %s 클라이언트 연결 (총 %d 개)", cam_id, len(self._ws_clients[cam_id]))
        try:
            await websocket.wait_closed()
        finally:
            self._ws_clients[cam_id].discard(websocket)
            logger.info("[ws] %s 클라이언트 해제 (남은 %d 개)", cam_id, len(self._ws_clients[cam_id]))

    async def _broadcast_loop(self, camera_id: str) -> None:
        """SHM 에서 새 프레임 읽고 JPEG 인코딩 후 WS 클라이언트에 브로드캐스트."""
        loop = asyncio.get_running_loop()

        # SHM reader 연결 — capture thread 가 SHM 만들 시간 부여
        reader: Optional[SharedMemoryReader] = None
        for attempt in range(20):  # 최대 ~6초 대기
            try:
                reader = SharedMemoryReader(camera_id)
                break
            except FileNotFoundError:
                await asyncio.sleep(0.3)
        if reader is None:
            logger.error("[ws/%s] SHM 연결 실패 — broadcast 중단", camera_id)
            return

        logger.info("[ws/%s] broadcast loop 시작", camera_id)
        try:
            while self._running.is_set():
                # 새 프레임 대기 (blocking → executor)
                frame = await loop.run_in_executor(None, reader.read_new, 1.0)
                if frame is None:
                    continue

                # WS 클라이언트 없으면 JPEG 인코딩 스킵 (CPU 절약)
                if not self._ws_clients[camera_id]:
                    continue

                # JPEG 인코딩 (CPU-bound → executor)
                quality = self._jpeg_quality
                jpeg_bytes = await loop.run_in_executor(None, self._encode_jpeg, frame, quality)
                if jpeg_bytes is None:
                    continue

                await self._broadcast_jpeg(camera_id, jpeg_bytes)
        except asyncio.CancelledError:
            pass
        finally:
            reader.close()
            logger.info("[ws/%s] broadcast loop 종료", camera_id)

    async def _broadcast_depth_loop(self, camera_id: str) -> None:
        """SHM 에서 depth 프레임 읽어 raw bytes 로 WS 클라이언트에 브로드캐스트.

        프로토콜: [4-byte big-endian length][raw Z16 bytes (H×W×2)]
        intrinsics 는 클라이언트 연결 시 _ws_handler 에서 별도 전송.
        """
        loop = asyncio.get_running_loop()
        shm_id = f"{camera_id}_depth"

        reader: Optional[SharedMemoryReader] = None
        for _ in range(20):
            try:
                reader = SharedMemoryReader(shm_id)
                break
            except FileNotFoundError:
                await asyncio.sleep(0.3)
        if reader is None:
            logger.error("[ws/%s] depth SHM 연결 실패 — depth broadcast 중단", camera_id)
            return

        # intrinsics 지연 수집 (open() 완료 타이밍 따라)
        if not self._depth_intrinsics.get(camera_id):
            for inst in self._instances:
                if inst.camera_id == camera_id and hasattr(inst._source, "depth_intrinsics_dict"):
                    intr = inst._source.depth_intrinsics_dict
                    if intr:
                        self._depth_intrinsics[camera_id] = intr

        logger.info("[ws/%s] depth broadcast loop 시작", camera_id)
        try:
            while self._running.is_set():
                frame = await loop.run_in_executor(None, reader.read_new, 1.0)
                if frame is None:
                    continue
                if not self._depth_ws_clients[camera_id]:
                    continue
                raw = frame.tobytes()
                payload = struct.pack(">I", len(raw)) + raw
                clients = list(self._depth_ws_clients[camera_id])
                results = await asyncio.gather(
                    *[ws.send(payload) for ws in clients],
                    return_exceptions=True,
                )
                for ws, result in zip(clients, results):
                    if isinstance(result, Exception):
                        self._depth_ws_clients[camera_id].discard(ws)
        except asyncio.CancelledError:
            pass
        finally:
            reader.close()
            logger.info("[ws/%s] depth broadcast loop 종료", camera_id)

    @staticmethod
    def _encode_jpeg(frame, quality: int) -> Optional[bytes]:
        ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
        if not ok:
            return None
        return buf.tobytes()

    async def _broadcast_jpeg(self, camera_id: str, jpeg_bytes: bytes) -> None:
        clients = self._ws_clients[camera_id]
        if not clients:
            return
        payload = struct.pack(">I", len(jpeg_bytes)) + jpeg_bytes
        clients_snapshot = list(clients)
        results = await asyncio.gather(
            *[ws.send(payload) for ws in clients_snapshot],
            return_exceptions=True,
        )
        for ws, result in zip(clients_snapshot, results):
            if isinstance(result, Exception):
                clients.discard(ws)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _load_config(config_path: str) -> tuple[list[dict], dict]:
    """YAML 설정 로드. cameras 리스트 + 글로벌 옵션 반환."""
    with open(config_path, "r", encoding="utf-8") as f:
        doc = yaml.safe_load(f) or {}
    cameras = doc.get("cameras", [])
    if not cameras:
        raise ValueError(f"{config_path}: cameras 리스트가 비어있음")
    globals_cfg = {
        "ws_port": int(doc.get("ws_port", DEFAULT_WS_PORT)),
        "jpeg_quality": int(doc.get("jpeg_quality", DEFAULT_JPEG_QUALITY)),
    }
    return cameras, globals_cfg


def main() -> None:
    parser = argparse.ArgumentParser("Jabis Camera Daemon (SHM + WebSocket)")
    parser.add_argument("--config", required=True, help="YAML 설정 파일 경로")
    parser.add_argument("--ws-port", type=int, help="WebSocket 포트 (config 의 ws_port override)")
    parser.add_argument("--jpeg-quality", type=int, help="JPEG 품질 (config override)")
    args = parser.parse_args()

    configs, globals_cfg = _load_config(args.config)
    ws_port = args.ws_port if args.ws_port else globals_cfg["ws_port"]
    jpeg_quality = args.jpeg_quality if args.jpeg_quality else globals_cfg["jpeg_quality"]

    daemon = CameraDaemon(configs, ws_port=ws_port, jpeg_quality=jpeg_quality)

    def _on_signal(signum, _frame):
        logger.info("종료 신호 수신 (signal=%d)", signum)
        daemon.stop()

    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)

    daemon.start()


if __name__ == "__main__":
    main()
