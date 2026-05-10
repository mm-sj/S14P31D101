"""1호기 비카메라 장비(LCD 터치패널, Jabra 스피커/마이크) 의 연결/끊김 SystemLog.

흐름은 vision.py 와 동일:
- 1호기 main.py 가 `/api/system/heartbeat/{device_id}` 로 1~2Hz POST
- 첫 heartbeat 시 _seen_devices 에 추가 + "📷 패턴" SystemLog broadcast
- watchdog 이 timeout 초과 시 "끊김" broadcast + _seen_devices 에서 제거
- FE 가 새로 WS 연결되면 살아있는 device 라벨을 replay (ws.py 에서 호출)
"""

from __future__ import annotations

import asyncio
import logging
import time

from fastapi import APIRouter
from pydantic import BaseModel

from app.core.device_manager import device_manager
from app.core.jetson_bridge import broadcast_to_fe

router = APIRouter(prefix="/api/system", tags=["system"])
logger = logging.getLogger(__name__)


# 서버측 화이트리스트 — 클라이언트가 임의 device_id/라벨을 spoofing 못 하도록 고정.
_DEVICE_LABEL: dict[str, str] = {
    "lcd": "🖥️ 터치 패널",
    "audio": "🎤 스피커/마이크",
}

# 첫 heartbeat 도달 시 1회 "연결됨" broadcast 한 device 추적.
_seen_devices: set[str] = set()


def get_connected_device_labels() -> list[str]:
    """현재 살아있는 device 라벨 — FE 새 WS 연결 시 replay 용."""
    return [_DEVICE_LABEL[did] for did in _DEVICE_LABEL if did in _seen_devices]


# 1Hz 정도의 heartbeat 가정. jitter / 일시 네트워크 지연 흡수 위해 timeout 6s.
_LIVENESS_TIMEOUT_SEC = 6.0
_LIVENESS_CHECK_INTERVAL_SEC = 1.0


class SystemEvent(BaseModel):
    level: str = "info"
    message: str


@router.post("/event")
async def system_event(event: SystemEvent):
    """1호기 voice 파이프라인 등 stateless 이벤트를 FE SystemLog 로 broadcast.

    state 저장 없음 — 1회성. wake/STT/E-Stop 같은 voice 이벤트용.
    level 은 클라이언트에서 받지만 message 만 신뢰 — UI 표시용 텍스트.
    """
    if event.level not in ("info", "warn", "error"):
        event.level = "info"
    try:
        await broadcast_to_fe({
            "type": "log",
            "data": {"level": event.level, "message": event.message},
        })
    except Exception as e:
        logger.debug("system event broadcast 실패: %s", e)
    return {"status": "ok"}


@router.post("/heartbeat/{device_id}")
async def heartbeat(device_id: str):
    """1호기 main.py 가 LCD/Audio 살아있을 때 호출. body 없음 — 라벨은 서버 고정."""
    if device_id not in _DEVICE_LABEL:
        return {"error": "Invalid device_id"}

    device_manager.touch(device_id)

    if device_id not in _seen_devices:
        _seen_devices.add(device_id)
        try:
            await broadcast_to_fe({
                "type": "log",
                "data": {"level": "info", "message": f"{_DEVICE_LABEL[device_id]} 연결됨"},
            })
        except Exception as e:
            logger.debug("device connect log broadcast 실패 (%s): %s", device_id, e)

    return {"status": "ok"}


async def device_liveness_watchdog():
    """vision.py 의 camera_liveness_watchdog 와 동일 패턴.

    1초마다 _seen_devices 순회, last_seen 으로부터 _LIVENESS_TIMEOUT_SEC 초과 시
    "... 연결 끊김" broadcast + _seen_devices 에서 제거. (재연결 시 첫-heartbeat
    로직이 자동으로 "연결됨" 다시 발송.)
    """
    while True:
        try:
            now = time.monotonic()
            for device_id in list(_seen_devices):
                last = device_manager.get_last_seen(device_id)
                if last == 0.0:
                    continue
                if now - last > _LIVENESS_TIMEOUT_SEC:
                    label = _DEVICE_LABEL.get(device_id, device_id)
                    _seen_devices.discard(device_id)
                    try:
                        await broadcast_to_fe({
                            "type": "log",
                            "data": {"level": "warn", "message": f"{label} 연결 끊김"},
                        })
                    except Exception as e:
                        logger.debug("device disconnect log broadcast 실패 (%s): %s", device_id, e)
        except Exception as e:
            logger.debug("device liveness watchdog 루프 에러: %s", e)
        await asyncio.sleep(_LIVENESS_CHECK_INTERVAL_SEC)
