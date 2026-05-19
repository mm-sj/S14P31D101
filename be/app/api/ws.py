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

# 연결된 디바이스 클라이언트 (1호기 LCD 등) 목록
# FE 와 별도 트래킹 — 디바이스용 메시지(e_stop 등)만 선별 송신.
_device_clients: list[WebSocket] = []


async def broadcast(message: str):
    """연결된 모든 FE 클라이언트에 메시지 전송.

    list(_clients) 스냅샷으로 순회 — await 중에 _clients 가 다른 곳에서
    변경돼도 이 broadcast 는 누락 없이 끝까지 시도. 이미 제거된 stale
    client 에 대해서는 remove 가드로 ValueError 회피.
    """
    disconnected = []
    for client in list(_clients):
        try:
            await client.send_text(message)
        except Exception:
            disconnected.append(client)

    for client in disconnected:
        if client in _clients:
            _clients.remove(client)
            logger.info("[ws] FE 클라이언트 제거 (연결 끊김)")


async def broadcast_to_devices(message: str):
    """연결된 모든 디바이스(1호기 등) 에 메시지 전송.

    FE 와 동일한 패턴(스냅샷 순회 + 끊긴 클라이언트 정리).
    e_stop / e_stop_resume 처럼 디바이스가 직접 반응해야 하는 이벤트 송신용.
    """
    disconnected = []
    for client in list(_device_clients):
        try:
            await client.send_text(message)
        except Exception:
            disconnected.append(client)

    for client in disconnected:
        if client in _device_clients:
            _device_clients.remove(client)
            logger.info("[ws] 디바이스 클라이언트 제거 (연결 끊김)")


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

    # 새로 연결된 FE 에게 이미 살아있는 카메라/장비들의 "연결됨" 로그 재전송 —
    # 첫 frame/heartbeat 도달 시점에 이 FE 가 아직 안 붙어있어 broadcast 가 유실됐을
    # 경우를 보정.
    try:
        from app.api.vision import get_connected_camera_labels
        from app.api.system import get_connected_device_labels
        for label in get_connected_camera_labels():
            await websocket.send_text(json.dumps({
                "type": "log",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "data": {"level": "info", "message": f"📷 {label} 연결됨"},
            }))
        for label in get_connected_device_labels():
            await websocket.send_text(json.dumps({
                "type": "log",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "data": {"level": "info", "message": f"{label} 연결됨"},
            }))
    except Exception as e:
        logger.debug(f"[ws] 장비 상태 replay 실패: {e}")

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


@router.websocket("/ws/device")
async def device_websocket_endpoint(websocket: WebSocket):
    """디바이스(1호기 LCD 등) WebSocket 엔드포인트.

    FE 와 별도 채널 — BE 는 e_stop / e_stop_resume 같은 디바이스 액션이 필요한
    이벤트만 `broadcast_to_devices()` 로 송신. 디바이스가 BE 로 보내는 메시지도
    여기서 받지만 현재는 로깅만 함.
    """
    await websocket.accept()
    _device_clients.append(websocket)
    logger.info(f"[ws/device] 디바이스 연결 (총 {len(_device_clients)}개)")

    try:
        while True:
            data = await websocket.receive_text()
            logger.debug(f"[ws/device] 디바이스로부터 수신: {data[:80]}")
    except WebSocketDisconnect:
        logger.info("[ws/device] 디바이스 연결 해제")
    finally:
        if websocket in _device_clients:
            _device_clients.remove(websocket)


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
        # task handle 을 app.state 에 저장 → shutdown 시 cancel + gather 가능.
        # 누락 시 BE uvicorn orphan + jetson_bridge while True retry spam 발생
        # (docs/bug/server/001_jetson_bridge_orphan_be_retry_spam.md).
        app.state.jetson_bridge_task = asyncio.create_task(jetson_bridge.run_bridge())

        # FE 테스트를 위한 가짜 데이터 시뮬레이션 시작
        app.state.mock_simulation_task = asyncio.create_task(mock_gen.run_simulation())

        # 하트비트 시작
        app.state.heartbeat_task = asyncio.create_task(_heartbeat_loop())

        # 카메라 liveness watchdog — 끊김 감지 시 SystemLog 발송
        from app.api.vision import camera_liveness_watchdog
        app.state.camera_watchdog_task = asyncio.create_task(camera_liveness_watchdog())

        # 장비(LCD/Audio) liveness watchdog
        from app.api.system import device_liveness_watchdog
        app.state.device_watchdog_task = asyncio.create_task(device_liveness_watchdog())

        logger.info("[ws] 브릿지, 시뮬레이터, heartbeat, 카메라/장비 watchdog 백그라운드 태스크 시작")

    @app.on_event("shutdown")
    async def _stop_background_tasks():
        """uvicorn SIGTERM 시 background task 명시 cancel + gather.

        누락 시 jetson_bridge.run_bridge() 의 while True retry 가 orphan 되어
        BE process 종료 안 됨 (docs/bug/server/001).
        """
        task_attrs = (
            "jetson_bridge_task",
            "mock_simulation_task",
            "heartbeat_task",
            "camera_watchdog_task",
            "device_watchdog_task",
        )
        tasks = [getattr(app.state, name, None) for name in task_attrs]
        tasks = [t for t in tasks if t is not None and not t.done()]
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        logger.info("[ws] background task 정리 완료 (%d 개)", len(tasks))
