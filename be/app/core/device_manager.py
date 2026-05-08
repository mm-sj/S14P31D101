"""1호기 비카메라 장비(LCD 터치패널, Jabra 스피커/마이크)의 liveness 추적.

vision_manager 와 같은 패턴이지만 frame stream 이 아닌 단순 heartbeat (1Hz~) 기반.
연결됨/끊김 SystemLog 자동화에 사용 — `be/app/api/system.py` 의 watchdog 이 소비.
"""

from __future__ import annotations

import time
from typing import Dict


class DeviceManager:
    """singleton — last heartbeat 시각만 기록."""

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialize()
        return cls._instance

    def _initialize(self) -> None:
        # 0.0 = 아직 한 번도 heartbeat 받은 적 없음.
        self.last_seen: Dict[str, float] = {}

    def touch(self, device_id: str) -> None:
        self.last_seen[device_id] = time.monotonic()

    def get_last_seen(self, device_id: str) -> float:
        return self.last_seen.get(device_id, 0.0)


device_manager = DeviceManager()
