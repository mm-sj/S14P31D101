"""BE WebSocket client — 1호기가 BE `/ws/device` 에 연결해 디바이스용 이벤트 구독.

웹 UI 에서 발동된 E-Stop / Resume 이 BE 를 거쳐 1호기로 도달하는 채널.
지금까지는 LCD → BE 단방향 (음성/터치 → ws_publisher → 2호기 → BE) 만 존재,
역방향 (FE → BE → 1호기 LCD) 채널이 없어 웹 UI E-Stop 시 LCD 화면이 갱신되지
않았다. 이 클라이언트가 그 누락을 메운다.

수신 메시지 → 콜백 디스패치:
    {"type": "e_stop", "data": {"eStopped": true, ...}}        → on_estop()
    {"type": "e_stop_resume", "data": {"eStopped": false}}     → on_estop_resume()
    {"type": "mode_change", "data": {"mode": "focus"}}         → on_mode_change(mode)

환경변수:
    BACKEND_HOST   BE 호스트 (default: 192.168.100.230)
    BACKEND_WS_PORT BE 포트 (default: 8000)
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
from typing import Callable, Optional

import websockets

logger = logging.getLogger("be_ws_client")

_BACKEND_HOST = os.getenv("BACKEND_HOST", "192.168.100.230")
_BACKEND_WS_PORT = os.getenv("BACKEND_WS_PORT", "8000")
DEFAULT_URI = f"ws://{_BACKEND_HOST}:{_BACKEND_WS_PORT}/ws/device"

CONNECT_TIMEOUT = 5.0
RETRY_DELAY = 3.0


class BeWsClient:
    """BE `/ws/device` 구독 클라이언트 (best-effort, 데몬 스레드).

    연결이 끊겨도 메인 파이프라인에는 영향 없도록 격리. 재연결은 자동.
    """

    def __init__(
        self,
        uri: str = DEFAULT_URI,
        on_estop: Optional[Callable[[], None]] = None,
        on_estop_resume: Optional[Callable[[], None]] = None,
        on_mode_change: Optional[Callable[[str], None]] = None,
        connect_timeout: float = CONNECT_TIMEOUT,
    ) -> None:
        self._uri = uri
        self._on_estop = on_estop
        self._on_estop_resume = on_estop_resume
        self._on_mode_change = on_mode_change
        self._connect_timeout = connect_timeout

        self._thread: Optional[threading.Thread] = None
        self._running = False

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(
            target=self._run_loop, daemon=True, name="be-ws-client"
        )
        self._thread.start()
        logger.info("BeWsClient started → %s", self._uri)

    def stop(self) -> None:
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=3.0)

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
                async with websockets.connect(
                    self._uri, open_timeout=self._connect_timeout
                ) as ws:
                    logger.info("BeWsClient connected: %s", self._uri)
                    await self._recv_loop(ws)
            except (ConnectionRefusedError, OSError, asyncio.TimeoutError) as e:
                logger.warning("BeWsClient connect failed: %s", e)
            except Exception as e:
                logger.error("BeWsClient unexpected: %s", e)
            finally:
                # graceful close 든 예외든 동일하게 backoff — BE 재시작 시 즉시 재연결 폭주 방지.
                if self._running:
                    await asyncio.sleep(RETRY_DELAY)

    async def _recv_loop(self, ws) -> None:
        try:
            async for raw in ws:
                if not self._running:
                    return
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    logger.debug("BeWsClient non-JSON: %s", str(raw)[:80])
                    continue
                self._dispatch(data)
        except websockets.ConnectionClosed:
            logger.warning("BeWsClient connection closed")
        except Exception as e:
            logger.warning("BeWsClient recv error: %s", e)

    def _dispatch(self, data: dict) -> None:
        msg_type = data.get("type", "")
        payload = data.get("data", {}) or {}

        if msg_type == "e_stop":
            # eStopped(camelCase) 키가 BE 표준. 안전하게 e_stopped 도 확인.
            estopped = payload.get("eStopped")
            if estopped is None:
                estopped = payload.get("e_stopped")
            if estopped and self._on_estop is not None:
                try:
                    self._on_estop()
                except Exception:
                    logger.exception("on_estop callback error")
            elif estopped is False and self._on_estop_resume is not None:
                # 일부 BE 경로가 e_stop type 으로 해제도 보낼 수 있음 → 호환 처리.
                try:
                    self._on_estop_resume()
                except Exception:
                    logger.exception("on_estop_resume callback error")

        elif msg_type == "e_stop_resume":
            if self._on_estop_resume is not None:
                try:
                    self._on_estop_resume()
                except Exception:
                    logger.exception("on_estop_resume callback error")

        elif msg_type == "mode_change":
            mode = payload.get("mode")
            if mode and self._on_mode_change is not None:
                try:
                    self._on_mode_change(mode)
                except Exception:
                    logger.exception("on_mode_change callback error")

        else:
            logger.debug("BeWsClient unhandled type: %s", msg_type)
