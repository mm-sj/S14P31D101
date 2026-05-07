"""졸음 감지 → tap_desk E2E 시뮬레이션 테스트.

실제 카메라 없이 TriggerPolicy의 졸음 상태 머신을 검증한다.
- 10초 눈 감김 → 경고(level=1)
- 추가 10초 → tap 트리거(level=2)
- 눈 뜨면 리셋
- 응답 시간 2초 이내 확인

실행:
    cd embedded
    uv run python -m pytest tests/vision/test_drowsy_trigger.py -v
"""
from __future__ import annotations

import time

import pytest

from vision.posture.trigger_policy import (
    DROWSY_FIRE_SEC,
    DROWSY_WARN_SEC,
    AlertEvent,
    TriggerPolicy,
)


class TestDrowsyStateMachine:
    """졸음 감지 상태 머신 단위 테스트."""

    def setup_method(self):
        self.policy = TriggerPolicy()

    def _tick(self, policy: TriggerPolicy, is_closed: bool, t: float) -> AlertEvent | None:
        return policy.update("normal", t, is_eyes_closed=is_closed)

    def test_no_alert_under_threshold(self):
        """10초 미만 눈 감김 → 알림 없음."""
        t = 0.0
        for _ in range(90):  # 9초 (0.1초 간격)
            t += 0.1
            event = self._tick(self.policy, True, t)
            if event is not None:
                pytest.fail(f"10초 미만에서 알림 발생: {event}")

    def test_warning_at_10s(self):
        """10초 눈 감김 → level=1 경고."""
        t = 0.0
        events = []
        for _ in range(110):  # 11초
            t += 0.1
            event = self._tick(self.policy, True, t)
            if event is not None:
                events.append(event)

        assert len(events) >= 1
        assert events[0].level == 1
        assert events[0].reason == "drowsy"

    def test_tap_trigger_at_20s(self):
        """10초 경고 후 추가 10초 → level=2 tap 트리거."""
        t = 0.0
        events = []
        for _ in range(210):  # 21초
            t += 0.1
            event = self._tick(self.policy, True, t)
            if event is not None:
                events.append(event)

        assert len(events) >= 2
        assert events[0].level == 1  # 경고
        assert events[1].level == 2  # tap 트리거
        assert events[1].reason == "drowsy"

    def test_reset_on_eyes_open(self):
        """눈 뜨면 누적 리셋 → 다시 10초부터 카운트."""
        t = 0.0
        # 8초 감김
        for _ in range(80):
            t += 0.1
            self._tick(self.policy, True, t)
        # 눈 뜸
        t += 0.1
        self._tick(self.policy, False, t)
        # 다시 9초 감김 → 알림 없어야 함
        for _ in range(90):
            t += 0.1
            event = self._tick(self.policy, True, t)
            if event is not None:
                pytest.fail(f"리셋 후 10초 미만에서 알림 발생: {event}")

    def test_repeat_cycle(self):
        """tap 발동 후 리셋 → 다시 20초 눈 감김 → 재발동."""
        t = 0.0
        events = []
        # 1차: 21초 눈 감김
        for _ in range(210):
            t += 0.1
            event = self._tick(self.policy, True, t)
            if event is not None:
                events.append(event)
        assert len(events) == 2

        # 눈 뜸
        t += 0.1
        self._tick(self.policy, False, t)

        # 2차: 21초 눈 감김
        events2 = []
        for _ in range(210):
            t += 0.1
            event = self._tick(self.policy, True, t)
            if event is not None:
                events2.append(event)
        assert len(events2) == 2
        assert events2[1].level == 2

    def test_neck_alert_independent(self):
        """졸음 감지와 자세 알림은 독립 동작."""
        t = 0.0
        # 눈 안 감고 turtle_neck 상태로 호출
        for _ in range(100):
            t += 0.1
            event = self.policy.update("turtle_neck", t, is_eyes_closed=False)
            # 30분 누적 전이므로 neck_alert 안 나옴
            assert event is None or event.reason != "drowsy"


class TestDrowsyResponseTime:
    """응답 시간 측정 (감지 → 이벤트 발행)."""

    def test_event_latency_under_2s(self):
        """TriggerPolicy 자체 처리 시간 << 2초 (실제 병목은 네트워크/TTS)."""
        policy = TriggerPolicy()
        t = 0.0
        start = time.perf_counter()

        # 10.1초 시뮬레이션 (경고 발동 시점)
        warn_event = None
        for _ in range(101):
            t += 0.1
            event = policy.update("normal", t, is_eyes_closed=True)
            if event is not None and event.level == 1:
                warn_event = event
                break

        elapsed = time.perf_counter() - start
        assert warn_event is not None, "경고 이벤트 미발생"
        assert elapsed < 0.1, f"TriggerPolicy 처리 시간 {elapsed:.3f}s (100ms 초과)"


class TestE2EScenario:
    """E2E 시나리오 3회 반복 테스트."""

    def _run_scenario(self) -> list[AlertEvent]:
        """1회 시나리오: 눈 감김 → 경고 → tap → 눈 뜸."""
        policy = TriggerPolicy()
        t = 0.0
        events = []

        # 21초 눈 감김
        for _ in range(210):
            t += 0.1
            event = policy.update("normal", t, is_eyes_closed=True)
            if event is not None:
                events.append(event)

        return events

    @pytest.mark.parametrize("trial", [1, 2, 3])
    def test_e2e_scenario(self, trial):
        """E2E 시나리오 반복 테스트 — 매 회 경고+tap 정상 발동."""
        events = self._run_scenario()

        assert len(events) >= 2, f"Trial {trial}: 이벤트 {len(events)}개 (최소 2개 필요)"
        assert events[0].level == 1, f"Trial {trial}: 첫 이벤트 level={events[0].level}"
        assert events[0].reason == "drowsy"
        assert events[1].level == 2, f"Trial {trial}: 두번째 이벤트 level={events[1].level}"
        assert events[1].reason == "drowsy"
