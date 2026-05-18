"""인프로세스 타이머 스케줄러 — schedule_alert 액션 처리.

LLM이 schedule_alert 액션을 반환하면 router에서 본 모듈의 schedule()을 호출.
delay_sec 후 사전 캐싱된 "알람이에요! 시간이 됐어요." 멘트를 재생한다.

한계:
- 인프로세스 (threading.Timer) — 프로세스 재시작 시 휘발.
- 시연용으로 충분. 영속화가 필요하면 SQLite/파일 기반으로 확장.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger("scheduler")

DEFAULT_ALERT_TEXT = "말해주신 시간이 됐어요!"


@dataclass
class ScheduledAlert:
    timer: threading.Timer
    fire_at: float  # unix epoch sec
    alert_text: str
    id: int


class AlertScheduler:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._next_id = 1
        self._alerts: dict[int, ScheduledAlert] = {}

    def schedule(self, delay_sec: float, alert_text: str = DEFAULT_ALERT_TEXT) -> int:
        """delay_sec 후 alert_text 발화. 핸들 id 반환."""
        with self._lock:
            aid = self._next_id
            self._next_id += 1

        def _fire() -> None:
            try:
                from tts.engine.player import speak, wait_for_idle_tts
                # 현재 재생 중인 TTS 끝날 때까지 대기 (사용자 응답 절단 방지).
                # timeout=10s 초과 시 강제 발화 — 알람 자체가 시간 약속이라 우선.
                if not wait_for_idle_tts(timeout=10.0):
                    logger.warning(f"[alert#{aid}] idle wait timeout — 강제 발화")
                logger.info(f"[alert#{aid}] 발화: '{alert_text}'")
                speak(alert_text)
            except Exception as e:
                logger.error(f"[alert#{aid}] 발화 실패: {e}")
            finally:
                with self._lock:
                    self._alerts.pop(aid, None)

        timer = threading.Timer(delay_sec, _fire)
        timer.daemon = True
        timer.start()
        with self._lock:
            self._alerts[aid] = ScheduledAlert(
                timer=timer, fire_at=time.time() + delay_sec, alert_text=alert_text, id=aid,
            )
        logger.info(f"[alert#{aid}] 예약: {delay_sec:.0f}s 후 '{alert_text}'")
        return aid

    def cancel(self, aid: int) -> bool:
        with self._lock:
            a = self._alerts.pop(aid, None)
        if a is None:
            return False
        a.timer.cancel()
        return True

    def list_pending(self) -> list[ScheduledAlert]:
        with self._lock:
            return list(self._alerts.values())


# 전역 인스턴스 — 운영/벤치 공통
GLOBAL_SCHEDULER = AlertScheduler()
