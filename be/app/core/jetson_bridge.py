"""
jetson_bridge.py

BE가 2호기 WebSocket 서버에 클라이언트로 접속하여
실시간 데이터를 수신하고, FE로 릴레이하는 브릿지.

연결 구조:
    2호기 WS 서버 ──► jetson_bridge (클라이언트) ──► ws.py ──► FE

수신하는 type 목록:
    - joint_state       : 관절 각도 (20Hz)
    - task_status       : 태스크 진행률
    - task_queue_update : 전체 태스크 큐
    - action_pending    : 3초 유예 알림
    - perception        : YOLO 감지 결과 (1호기 → 2호기 경유)
    - e_stop            : 긴급 정지 이벤트 (1호기 KWS → 2호기 경유)
"""

import asyncio
import json
import logging

import websockets
from websockets.exceptions import ConnectionClosed
from app.core.state_manager import state_manager
from app.core.config import settings

logger = logging.getLogger(__name__)

# FE에 브로드캐스트할 함수 — ws.py에서 주입
_broadcast_fn = None


def set_broadcast(fn):
    """ws.py가 시작될 때 broadcast 함수를 여기에 등록"""
    global _broadcast_fn
    _broadcast_fn = fn


async def _relay(message: str):
    """수신한 메시지를 FE로 릴레이"""
    if _broadcast_fn is None:
        return
    try:
        await _broadcast_fn(message)
    except Exception as e:
        logger.warning(f"[bridge] relay 실패: {e}")


async def run_bridge():
    """
    2호기 WS 서버에 접속하여 메시지를 수신하고 FE로 릴레이.
    연결이 끊기면 5초 후 자동 재접속.
    """
    url = settings.jetson_ws_url
    while True:
        try:
            logger.info(f"[bridge] 2호기 연결 시도: {url}")
            async with websockets.connect(url) as ws:
                logger.info("[bridge] 2호기 연결 성공 ✅")
                state_manager.update_state({"connection": "connected", "real_connection": True})
                async for raw in ws:
                    try:
                        msg = json.loads(raw)
                        msg_type = msg.get("type", "unknown")
                        logger.debug(f"[bridge] 수신: {msg_type}")
                        await _relay(raw)   # 원본 JSON 문자열 그대로 FE로 전달
                    except json.JSONDecodeError:
                        logger.warning(f"[bridge] JSON 파싱 실패: {raw[:80]}")

        except ConnectionClosed:
            logger.warning("[bridge] 2호기 연결 종료, 재접속 대기...")
            state_manager.update_state({"connection": "disconnected", "real_connection": False})
        except Exception as e:
            logger.warning(f"[bridge] 연결 실패: {e}, 5초 후 재시도")
            state_manager.update_state({"connection": "disconnected", "real_connection": False})

        await asyncio.sleep(5)  # 재접속 대기
