"""WebSocket publisher — ModeState 변경을 2호기 서버로 전파 + 2호기 broadcast 수신.

ModeState.subscribe 콜백 → 내부 큐 → 백그라운드 asyncio 워커가 WS 송신.
docs/07 §4 status 스키마 준수. 연결 실패 시 warn만, 메인 파이프라인 영향 없음.

v2 변경 (S14P31D101-263):
  - send_estop_resume() 추가 (프로토콜 §5 e_stop_resume)
  - _worker()에 수신 태스크 추가: 2호기 broadcast(status.arm_state) 감지
    → on_robot_moving 콜백으로 LCD SerialBridge에 전달
  - set_on_robot_moving() setter로 콜백 지연 등록 가능

환경변수 (S14P31D101-307):
- BACKEND_HOST: BE 호스트 (default: 192.168.100.230)

사용 예:
    from network.ws_publisher import WSPublisher
    pub = WSPublisher()  # default DEFAULT_URI 사용
    # 또는 시연/평가 환경 override:
    #   BACKEND_HOST=127.0.0.1 python -m main
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import queue
import threading
from datetime import datetime, timezone
from typing import Callable, Optional

import websockets

from mode.state import MODE_STATE, ModeState
from vision.perception_bus import PerceptionBus

logger = logging.getLogger("ws_publisher")

_BACKEND_HOST = os.getenv("BACKEND_HOST", "192.168.100.230")
DEFAULT_URI = f"ws://{_BACKEND_HOST}:9000/ws"
CONNECT_TIMEOUT = 3.0
RETRY_DELAY = 2.0
QUEUE_MAXSIZE = 100


class WSPublisher:
    """ModeState 변경 → WebSocket 발행 (best-effort)."""

    def __init__(
        self,
        uri: str = DEFAULT_URI,
        mode_state: ModeState = MODE_STATE,
        connect_timeout: float = CONNECT_TIMEOUT,
        perception_bus: Optional[PerceptionBus] = None,
    ) -> None:
        self._uri = uri
        self._state = mode_state
        self._connect_timeout = connect_timeout
        self._queue: queue.Queue = queue.Queue(maxsize=QUEUE_MAXSIZE)
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._subscribed = False
        self._perception_bus = perception_bus
        self._on_robot_moving: Optional[Callable[[], None]] = None
        self._on_task_status: Optional[Callable[[str, str], None]] = None

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._state.subscribe(self._on_mode_change)
        self._subscribed = True
        self._thread = threading.Thread(target=self._run_loop, daemon=True, name="ws-publisher")
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._subscribed:
            self._state.unsubscribe(self._on_mode_change)
            self._subscribed = False
        try:
            self._queue.put_nowait(None)  # sentinel
        except queue.Full:
            pass
        if self._thread is not None:
            self._thread.join(timeout=5.0)

    def _on_mode_change(self, old: str, new: str, source: str) -> None:
        msg = {
            "type": "status",
            "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "mode": new,
            "previous_mode": old,
            "source": source,
        }
        try:
            self._queue.put_nowait(msg)
        except queue.Full:
            logger.warning("ws_publisher queue full, dropping message")

    def set_on_robot_moving(self, callback: Callable[[], None]) -> None:
        """2호기 arm_state "moving" 감지 시 호출될 콜백 등록. LCD bridge용."""
        self._on_robot_moving = callback

    def set_on_task_status(self, callback: Callable[[str, str], None]) -> None:
        """2호기 task_status 수신 시 호출될 콜백 등록. LCD bridge용.

        callback(status: str, target_object: str)
          status       — "executing" | "complete" | "failed" | "pending" | "cancelled"
          target_object — 태스크 대상 물체 (e.g. "cup"), 없으면 빈 문자열
        """
        self._on_task_status = callback

    def send_estop(self, reason: str = "Voice E-Stop") -> None:
        """E-Stop 이벤트를 2호기로 즉시 발행. 음성 "멈춰" 키워드 핸들러에서 호출.

        FE useJabisWebSocket 은 data.eStopped(camelCase) 로 게이팅하므로 source 에서 박아둠.
        BE 의 snakeToCamel 변환은 어차피 통과시키지만, 모든 consumer 에게 self-describing payload 보장.
        """
        msg = {
            "type": "e_stop",
            "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "data": {"eStopped": True, "reason": reason},
        }
        try:
            self._queue.put_nowait(msg)
        except queue.Full:
            logger.warning("ws_publisher queue full, dropping e_stop")

    def send_estop_resume(self) -> None:
        """E-Stop 해제를 2호기로 발행. LCD 터치 Resume에서 호출.

        send_estop 과 대칭으로 data.eStopped=False 명시 — FE 가 같은 게이트 사용.
        """
        msg = {
            "type": "e_stop_resume",
            "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "data": {"eStopped": False},
        }
        try:
            self._queue.put_nowait(msg)
        except queue.Full:
            logger.warning("ws_publisher queue full, dropping e_stop_resume")

    def send_stt_command(self, text: str) -> None:
        """STT 결과 텍스트와 perception 스냅샷을 stt_command 메시지로 큐에 넣는다.

        coordinator의 _on_text에서 호출. ws 워커가 큐에서 꺼내 2호기로 전송.
        objects는 None이거나 빈 리스트일 수 있음(perception 미통합 또는 카메라 없음).
        """
        objects: list[dict] = []
        if self._perception_bus is not None:
            perception = self._perception_bus.latest(stale_after=2.0)
            if perception is not None:
                objects = perception.get("objects", [])

        msg = {
            "type": "stt_command",
            "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "text": text,
            "objects": objects or [],
        }
        try:
            self._queue.put_nowait(msg)
        except queue.Full:
            logger.warning("ws_publisher queue full, dropping stt_command")

    def _run_loop(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._worker())
        finally:
            loop.close()

    async def _heartbeat_loop(self, ws) -> Optional[str]:
        """5초마다 heartbeat를 2호기로 전송. 서버 10초 watchdog 유지용."""
        try:
            while self._running:
                hb = {"type": "heartbeat", "timestamp": str(asyncio.get_running_loop().time())}
                await ws.send(json.dumps(hb))
                logger.debug("ws_publisher heartbeat sent")
                await asyncio.sleep(5.0)
        except websockets.ConnectionClosed:
            logger.warning("ws_publisher heartbeat: connection closed")
        except Exception as e:
            logger.warning(f"ws_publisher heartbeat error: {e}")
        return None

    async def _worker(self) -> None:
        while self._running:
            try:
                async with websockets.connect(self._uri, open_timeout=self._connect_timeout) as ws:
                    logger.info(f"ws_publisher connected to {self._uri}")
                    # 송신/수신/heartbeat를 병렬로 실행. 하나라도 끝나면 reconnect.
                    done, pending = await asyncio.wait(
                        [
                            asyncio.ensure_future(self._send_loop(ws)),
                            asyncio.ensure_future(self._recv_loop(ws)),
                            asyncio.ensure_future(self._heartbeat_loop(ws)),
                        ],
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    for t in pending:
                        t.cancel()
                    # sentinel(None)으로 종료된 경우
                    for t in done:
                        if t.result() == "sentinel":
                            return
            except (ConnectionRefusedError, OSError, asyncio.TimeoutError) as e:
                logger.warning(f"ws_publisher connect failed: {e}, retry in {RETRY_DELAY}s")
                await asyncio.sleep(RETRY_DELAY)
            except Exception as e:
                logger.error(f"ws_publisher unexpected: {e}")
                await asyncio.sleep(RETRY_DELAY)

    async def _send_loop(self, ws) -> Optional[str]:
        """큐에서 메시지를 꺼내 2호기로 송신."""
        while self._running:
            msg = await asyncio.get_running_loop().run_in_executor(None, self._queue.get)
            if msg is None:
                return "sentinel"
            try:
                await ws.send(json.dumps(msg, ensure_ascii=False))
                logger.debug(f"ws_publisher sent: {msg}")
            except Exception as e:
                logger.warning(f"ws_publisher send failed: {e}, reconnecting")
                return None
        return None

    async def _recv_loop(self, ws) -> Optional[str]:
        """2호기 broadcast 메시지를 수신. arm_state 'moving' 감지 시 콜백 호출."""
        try:
            async for raw in ws:
                if not self._running:
                    return None
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                msg_type = data.get("type", "")
                # 2호기 status broadcast에서 arm_state "moving" 감지
                if msg_type == "status":
                    arm_state = data.get("arm_state", {})
                    if any(v == "moving" for v in arm_state.values()):
                        if self._on_robot_moving is not None:
                            try:
                                self._on_robot_moving()
                            except Exception:
                                logger.exception("on_robot_moving callback error")
                elif msg_type == "task_status":
                    if self._on_task_status is not None:
                        status = data.get("status", "")
                        target_object = data.get("target_object", "") or ""
                        try:
                            self._on_task_status(status, target_object)
                        except Exception:
                            logger.exception("on_task_status callback error")
        except websockets.ConnectionClosed:
            logger.warning("ws_publisher recv: connection closed")
        except Exception as e:
            logger.warning(f"ws_publisher recv error: {e}")
        return None
