"""물체 인식 결과(perception)를 모듈 간에 공유하는 버스 (threading 기반).

YOLO 모듈이 perception JSON을 publish하고,
STT/LLM 같은 컨슈머는 필요한 시점에 latest()로 최신 값을 읽습니다.

Push 방식의 단일 슬롯 구조라, 큐처럼 누적하지 않고 항상 가장 최근 값만 보관합니다.
오래된 perception은 신뢰할 수 없으므로 stale_after로 만료를 체크할 수 있습니다.
"""
from __future__ import annotations

import threading
import time
from typing import Optional


class PerceptionBus:
    """YOLO perception 결과를 모듈 간에 공유합니다.

    사용 예시::

        bus = PerceptionBus()

        # YOLO 모듈 (publisher)
        def yolo_loop():
            while running:
                result = run_yolo()
                bus.publish(result)

        # STT 모듈 (consumer)
        def on_utterance_end(text: str):
            perception = bus.latest(stale_after=2.0)
            if perception is None:
                logger.warning("perception stale or missing")
                return
            send_to_arm_jetson({"text": text, "objects": perception["objects"]})
    """

    def __init__(self) -> None:
        self._latest: Optional[dict] = None
        self._updated_at: float = 0.0
        self._lock: threading.Lock = threading.Lock()

    def publish(self, perception: dict) -> None:
        """최신 perception 값을 갱신합니다."""
        with self._lock:
            self._latest = perception
            self._updated_at = time.monotonic()

    def latest(self, stale_after: Optional[float] = None) -> Optional[dict]:
        """현재 보관된 최신 perception을 반환합니다.

        Args:
            stale_after: 이 초보다 오래된 값이면 None을 반환합니다.
                None이면 만료 체크를 하지 않습니다.

        Returns:
            perception dict 또는 None.
        """
        with self._lock:
            if self._latest is None:
                return None
            if stale_after is not None:
                age = time.monotonic() - self._updated_at
                if age > stale_after:
                    return None
            return self._latest

    def age_seconds(self) -> Optional[float]:
        """마지막 publish 이후 경과 시간(초). publish 전이면 None."""
        with self._lock:
            if self._latest is None:
                return None
            return time.monotonic() - self._updated_at
