"""WebSocket publisher — ModeState 변경을 2호기 서버로 전파.

ModeState.subscribe 콜백 → 내부 큐 → 백그라운드 asyncio 워커가 WS 송신.
docs/07 §4 status 스키마 준수. 연결 실패 시 warn만, 메인 파이프라인 영향 없음.

Server 수신 측(embedded/network/server.py)은 현재 type=status 전용 핸들러가
없지만(echo만 돌아옴), WSPublisher는 "발행만" 책임진다. BE/2호기 합의는
후속 티켓(132 BE pending 참조).

사용 예:
    from network.ws_publisher import WSPublisher
    pub = WSPublisher(uri="ws://192.168.10.2:9000/ws")
    pub.start()  # ModeState에 자동 구독
    # ... router/coordinator가 ModeState.set() 호출할 때마다 WS로 전파 ...
    pub.stop()
"""

from __future__ import annotations

import asyncio
import json
import logging
import queue
import threading
from datetime import datetime, timezone
from typing import Optional

import websockets

from mode.state import MODE_STATE, ModeState
from vision.perception_bus import PerceptionBus

logger = logging.getLogger("ws_publisher")

DEFAULT_URI = "ws://192.168.10.2:9000/ws"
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

    def send_estop(self, reason: str = "Voice E-Stop") -> None:
        """E-Stop 이벤트를 2호기로 즉시 발행. 음성 "멈춰" 키워드 핸들러에서 호출."""
        msg = {
            "type": "e_stop",
            "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "data": {"reason": reason},
        }
        try:
            self._queue.put_nowait(msg)
        except queue.Full:
            logger.warning("ws_publisher queue full, dropping e_stop")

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

    async def _worker(self) -> None:
        while self._running:
            try:
                async with websockets.connect(self._uri, open_timeout=self._connect_timeout) as ws:
                    logger.info(f"ws_publisher connected to {self._uri}")
                    while self._running:
                        msg = await asyncio.get_event_loop().run_in_executor(
                            None, self._queue.get
                        )
                        if msg is None:  # stop sentinel
                            return
                        try:
                            await ws.send(json.dumps(msg, ensure_ascii=False))
                            logger.debug(f"ws_publisher sent: {msg}")
                        except Exception as e:
                            logger.warning(f"ws_publisher send failed: {e}, reconnecting")
                            break
            except (ConnectionRefusedError, OSError, asyncio.TimeoutError) as e:
                logger.warning(f"ws_publisher connect failed: {e}, retry in {RETRY_DELAY}s")
                await asyncio.sleep(RETRY_DELAY)
            except Exception as e:
                logger.error(f"ws_publisher unexpected: {e}")
                await asyncio.sleep(RETRY_DELAY)
