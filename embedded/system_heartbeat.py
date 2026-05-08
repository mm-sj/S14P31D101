"""1호기 비카메라 장비(LCD 터치패널, Jabra 스피커/마이크)의 BE heartbeat 송신.

BE `/api/system/heartbeat/{device_id}` 를 1호기 main.py 에서 주기적으로 POST.
- LCD: SerialBridge 의 시리얼 포트가 open 상태일 때 'lcd' heartbeat
- Audio: sounddevice 디바이스 목록에 Jabra 가 보일 때 'audio' heartbeat

BE 호출 실패는 silent — 1호기 로컬 동작에는 영향 없음.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from typing import Optional

import requests

logger = logging.getLogger("system_heartbeat")

_HEARTBEAT_INTERVAL_SEC = 2.0  # BE 측 timeout 6s 와 호흡 — 3 ticks 마진


def _be_url() -> Optional[str]:
    host = os.getenv("BACKEND_HOST", "").strip()
    return f"http://{host}:8000" if host else None


def post_event(message: str, level: str = "info") -> None:
    """BE `/api/system/event` 로 1회성 SystemLog 메시지 push.

    voice 파이프라인(wake/STT/E-Stop) 등 stateless 이벤트 알림용. BE 호출 실패는
    silent — 1호기 동작에 영향 없음. BACKEND_HOST 미설정 시 no-op.
    """
    be_url = _be_url()
    if not be_url:
        return
    try:
        requests.post(
            f"{be_url}/api/system/event",
            json={"level": level, "message": message},
            timeout=0.5,
        )
    except Exception as e:
        logger.debug("event POST 실패 (%s): %s", message[:40], e)


def _audio_present() -> bool:
    """Jabra mic/speaker 가 input 또는 output 으로 보이면 True."""
    try:
        import sounddevice as sd
        for dev in sd.query_devices():
            name = (dev.get("name") or "").lower()
            if "jabra" in name:
                return True
    except Exception as e:
        logger.debug("sounddevice query 실패: %s", e)
    return False


def _post_heartbeat(be_url: str, device_id: str) -> None:
    try:
        requests.post(f"{be_url}/api/system/heartbeat/{device_id}", timeout=0.5)
    except Exception as e:
        logger.debug("heartbeat POST 실패 (%s): %s", device_id, e)


def _loop(be_url: str, lcd_bridge) -> None:
    while True:
        # LCD: SerialBridge 가 None 이거나(--lcd-port=none) serial 미오픈이면 skip
        if lcd_bridge is not None:
            ser = getattr(lcd_bridge, "_serial", None)
            if ser is not None and getattr(ser, "is_open", False):
                _post_heartbeat(be_url, "lcd")

        if _audio_present():
            _post_heartbeat(be_url, "audio")

        time.sleep(_HEARTBEAT_INTERVAL_SEC)


def start_heartbeat_thread(lcd_bridge) -> Optional[threading.Thread]:
    """BACKEND_HOST 환경변수 기반으로 BE URL 만들고 데몬 스레드 가동.

    BACKEND_HOST 비어있으면 시작 안 함 (1호기 단독 동작 모드).
    """
    be_url = _be_url()
    if not be_url:
        logger.info("BACKEND_HOST 미설정 — system heartbeat 비활성화")
        return None

    th = threading.Thread(
        target=_loop, args=(be_url, lcd_bridge), daemon=True, name="system-heartbeat",
    )
    th.start()
    logger.info("system heartbeat 시작 (be_url=%s, interval=%.1fs)", be_url, _HEARTBEAT_INTERVAL_SEC)
    return th
