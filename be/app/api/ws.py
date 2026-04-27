"""
ws.py

FE(웹 대시보드)에 WebSocket 엔드포인트를 제공하는 라우터.
2호기에서 받은 실시간 데이터를 연결된 모든 FE 클라이언트에 브로드캐스트.

엔드포인트:
    WS /ws

메시지 포맷 (type 기반):
    {"type": "joint_state",       "timestamp": "...", "data": {...}}
    {"type": "task_status",       "timestamp": "...", "data": {...}}
    {"type": "task_queue_update", "timestamp": "...", "data": {...}}
    {"type": "action_pending",    "timestamp": "...", "data": {...}}
    {"type": "perception",        "timestamp": "...", "data": {...}}
    {"type": "e_stop",            "timestamp": "...", "data": {...}}
    {"type": "heartbeat",         "timestamp": "..."}
"""

import asyncio
import json
import logging
import time
from datetime import datetime, timezone

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.core import jetson_bridge
from app.core.mock_generator import mock_gen
from app.core.state_manager import state_manager

logger = logging.getLogger(__name__)
router = APIRouter()

# 연결된 FE 클라이언트 목록
_clients: list[WebSocket] = []


async def broadcast(message: str):
    """연결된 모든 FE 클라이언트에 메시지 전송"""
    disconnected = []
    for client in _clients:
        try:
            await client.send_text(message)
        except Exception:
            disconnected.append(client)

    for client in disconnected:
        _clients.remove(client)
        logger.info("[ws] FE 클라이언트 제거 (연결 끊김)")


async def _heartbeat_loop():
    """30초마다 heartbeat 전송 (FE 연결 상태 확인용)"""
    start_time = time.time()
    while True:
        await asyncio.sleep(30)
        uptime_sec = int(time.time() - start_time)
        msg = json.dumps({
            "type": "heartbeat",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": {
                "uptime_sec": uptime_sec
            }
        })
        await broadcast(msg)


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    _clients.append(websocket)
    logger.info(f"[ws] FE 클라이언트 연결 (총 {len(_clients)}개)")

    try:
        while True:
            # FE에서 오는 메시지 수신 대기 (action-confirm 등 향후 확장용)
            data = await websocket.receive_text()
            logger.debug(f"[ws] FE로부터 수신: {data[:80]}")
    except WebSocketDisconnect:
        logger.info("[ws] FE 클라이언트 연결 해제")
    finally:
        if websocket in _clients:
            _clients.remove(websocket)


def setup(app):
    """
    main.py의 startup 이벤트에서 호출.
    - broadcast 함수를 jetson_bridge 및 mock_generator에 등록
    - 브릿지 및 시뮬레이션 백그라운드 태스크 시작
    """
    jetson_bridge.set_broadcast(broadcast)
    mock_gen.set_broadcast(broadcast)

    @app.on_event("startup")
    async def _start_background_tasks():
        # 실제 로봇 연결 브릿지 시작
        asyncio.create_task(jetson_bridge.run_bridge())
        
        # FE 테스트를 위한 가짜 데이터 시뮬레이션 시작
        asyncio.create_task(mock_gen.run_simulation())
        
        # 하트비트 시작
        asyncio.create_task(_heartbeat_loop())
        
        logger.info("[ws] 브릿지, 시뮬레이터, heartbeat 백그라운드 태스크 시작")
