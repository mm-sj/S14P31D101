"""TriggerPolicy + DismissWatcher 단위 테스트.

시간을 mock해서 카메라 없이 실행 가능.

실행:
  cd embedded
  uv run python -m pytest tests/vision/test_trigger_policy.py -v
"""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from vision.posture.trigger_policy import (
    ALERT_THRESHOLD_SEC,
    COOLDOWN_SEC,
    RECOVERY_SEC,
    AlertEvent,
    TriggerPolicy,
)
from vision.posture.dismiss_ipc import (
    DISMISS_FILE,
    DISMISS_SEC,
    DismissWatcher,
    is_dismiss_text,
    request_dismiss,
)


# ── 헬퍼 ─────────────────────────────────────────────────────────────────────

def _feed_bad(policy: TriggerPolicy, start: float, duration: float, step: float = 1.0):
    """start부터 duration초 동안 turtle_neck 상태를 step 간격으로 feed."""
    t = start
    last_event = None
    while t < start + duration:
        ev = policy.update("turtle_neck", t)
        if ev:
            last_event = ev
        t += step
    return last_event


def _feed_normal(policy: TriggerPolicy, start: float, duration: float, step: float = 1.0):
    """start부터 duration초 동안 normal 상태를 feed."""
    t = start
    while t < start + duration:
        policy.update("normal", t)
        t += step


# ── TriggerPolicy 테스트 ──────────────────────────────────────────────────────

class TestTriggerPolicyAccumulation(unittest.TestCase):
    """30분 누적 기본 동작."""

    def test_30분_미만에서는_알림_없음(self):
        policy = TriggerPolicy()
        event = _feed_bad(policy, start=0, duration=ALERT_THRESHOLD_SEC - 1)
        self.assertIsNone(event)

    def test_30분_달성_시_1단계_알림(self):
        policy = TriggerPolicy()
        event = _feed_bad(policy, start=0, duration=ALERT_THRESHOLD_SEC + 1)
        self.assertIsNotNone(event)
        self.assertEqual(event.level, 1)
        self.assertEqual(event.reason, "neck_alert")

    def test_알림_발동_후_누적_리셋되어_다시_30분_필요(self):
        policy = TriggerPolicy()
        # 1단계 발동
        _feed_bad(policy, start=0, duration=ALERT_THRESHOLD_SEC + 1)

        # 쿨다운(20분) 이후에도 바로 알림 안 남 — 누적이 리셋됐으므로
        cooldown = COOLDOWN_SEC[1]
        restart = ALERT_THRESHOLD_SEC + 1 + cooldown + 1
        event = _feed_bad(policy, start=restart, duration=ALERT_THRESHOLD_SEC - 1)
        self.assertIsNone(event)

    def test_연속_3회_발동_시_단계_올라감(self):
        policy = TriggerPolicy()
        t = 0.0
        levels = []

        for expected_level in [1, 2, 3]:
            # 30분 누적
            ev = _feed_bad(policy, start=t, duration=ALERT_THRESHOLD_SEC + 1)
            self.assertIsNotNone(ev)
            levels.append(ev.level)
            t += ALERT_THRESHOLD_SEC + 1

            # 쿨다운 소진
            cooldown = COOLDOWN_SEC[expected_level]
            t += cooldown + 1

        self.assertEqual(levels, [1, 2, 3])

    def test_단계는_3에서_더_이상_올라가지_않음(self):
        policy = TriggerPolicy()
        t = 0.0

        for _ in range(4):  # 4회 발동 시도
            _feed_bad(policy, start=t, duration=ALERT_THRESHOLD_SEC + 1)
            t += ALERT_THRESHOLD_SEC + 1
            t += COOLDOWN_SEC[3] + 1

        # 4회차에도 level은 3
        ev = _feed_bad(policy, start=t, duration=ALERT_THRESHOLD_SEC + 1)
        self.assertIsNotNone(ev)
        self.assertEqual(ev.level, 3)


class TestTriggerPolicyRecovery(unittest.TestCase):
    """정상 자세 1분 유지 시 리셋 동작."""

    def test_정상_1분_유지_시_누적_리셋(self):
        policy = TriggerPolicy()
        # 29분 나쁜 자세 누적
        _feed_bad(policy, start=0, duration=ALERT_THRESHOLD_SEC - 60)

        # 정상 1분 유지 → 리셋
        _feed_normal(policy, start=ALERT_THRESHOLD_SEC - 60, duration=RECOVERY_SEC + 1)

        # 이후 다시 29분 나쁜 자세 → 알림 없어야 함 (누적이 0부터 시작)
        t = ALERT_THRESHOLD_SEC - 60 + RECOVERY_SEC + 1
        event = _feed_bad(policy, start=t, duration=ALERT_THRESHOLD_SEC - 1)
        self.assertIsNone(event)

    def test_정상_1분_미만은_리셋_안_됨(self):
        policy = TriggerPolicy()
        # 29분 누적
        _feed_bad(policy, start=0, duration=ALERT_THRESHOLD_SEC - 60)

        # 정상 59초 (1분 미만)
        _feed_normal(policy, start=ALERT_THRESHOLD_SEC - 60, duration=RECOVERY_SEC - 1)

        # 이후 61초 더 나쁜 자세 → 30분 달성 → 알림 떠야 함
        t = ALERT_THRESHOLD_SEC - 60 + RECOVERY_SEC - 1
        event = _feed_bad(policy, start=t, duration=62)
        self.assertIsNotNone(event)

    def test_정상_1분_유지_시_단계도_1로_리셋(self):
        policy = TriggerPolicy()
        t = 0.0

        # 2단계까지 올림
        _feed_bad(policy, start=t, duration=ALERT_THRESHOLD_SEC + 1)
        t += ALERT_THRESHOLD_SEC + 1 + COOLDOWN_SEC[1] + 1
        _feed_bad(policy, start=t, duration=ALERT_THRESHOLD_SEC + 1)
        t += ALERT_THRESHOLD_SEC + 1

        # 정상 1분 유지 → 단계 리셋
        _feed_normal(policy, start=t, duration=RECOVERY_SEC + 1)
        t += RECOVERY_SEC + 1

        # 다시 30분 누적 → 1단계여야 함
        ev = _feed_bad(policy, start=t, duration=ALERT_THRESHOLD_SEC + 1)
        self.assertIsNotNone(ev)
        self.assertEqual(ev.level, 1)


class TestTriggerPolicyCooldown(unittest.TestCase):
    """쿨다운 중 알림 억제."""

    def test_쿨다운_중에는_알림_없음(self):
        # COOLDOWN_SEC[1]=20분 < ALERT_THRESHOLD_SEC=30분 이므로
        # 쿨다운 이내(20분 미만)에서는 30분을 채울 수 없어 알림이 뜨지 않음
        policy = TriggerPolicy()
        # 1단계 발동
        _feed_bad(policy, start=0, duration=ALERT_THRESHOLD_SEC + 1)

        # 쿨다운(20분) 만료 전까지만 feed
        t = ALERT_THRESHOLD_SEC + 1
        event = _feed_bad(policy, start=t, duration=COOLDOWN_SEC[1] - 1)
        self.assertIsNone(event)

    def test_쿨다운_만료_후_30분_누적_시_알림(self):
        policy = TriggerPolicy()
        _feed_bad(policy, start=0, duration=ALERT_THRESHOLD_SEC + 1)

        # 쿨다운 소진 + 30분 누적
        t = ALERT_THRESHOLD_SEC + 1 + COOLDOWN_SEC[1] + 1
        event = _feed_bad(policy, start=t, duration=ALERT_THRESHOLD_SEC + 1)
        self.assertIsNotNone(event)
        self.assertEqual(event.level, 2)


class TestTriggerPolicyDismiss(unittest.TestCase):
    """dismiss 호출 시 알림 억제."""

    def test_dismiss_중에는_30분_달성해도_알림_없음(self):
        policy = TriggerPolicy()
        policy.dismiss(now=0.0)  # 지금 dismiss

        event = _feed_bad(policy, start=1, duration=ALERT_THRESHOLD_SEC + 1)
        self.assertIsNone(event)

    def test_dismiss_만료_후에는_정상_발동(self):
        policy = TriggerPolicy()
        policy.dismiss(now=0.0)

        # dismiss 만료 이후 시점 (1시간 + 1초)
        t = DISMISS_SEC + 1
        event = _feed_bad(policy, start=t, duration=ALERT_THRESHOLD_SEC + 1)
        self.assertIsNotNone(event)

    def test_5초_이상_공백은_누적_안_됨(self):
        """카메라 손실 등으로 프레임이 끊겼을 때 공백을 누적하지 않음."""
        policy = TriggerPolicy()
        policy.update("turtle_neck", 0.0)
        # 10초 공백 후 재개
        ev = policy.update("turtle_neck", 10.0)
        self.assertIsNone(ev)
        self.assertAlmostEqual(policy._accumulated_bad_sec, 0.0, places=1)


# ── DismissWatcher 테스트 ─────────────────────────────────────────────────────

class TestDismissWatcher(unittest.TestCase):
    """파일 기반 IPC 동작 확인."""

    def setUp(self):
        # 테스트마다 임시 파일 경로로 패치
        self._tmp = tempfile.NamedTemporaryFile(delete=False, suffix="_dismiss")
        self._tmp.close()
        self._patcher = patch("vision.posture.dismiss_ipc.DISMISS_FILE", Path(self._tmp.name))
        self._patcher.start()

    def tearDown(self):
        self._patcher.stop()
        Path(self._tmp.name).unlink(missing_ok=True)

    def test_파일_없으면_check_False(self):
        Path(self._tmp.name).unlink(missing_ok=True)
        watcher = DismissWatcher()
        self.assertFalse(watcher.check(now=0.0))

    def test_새_dismiss_요청_감지(self):
        request_dismiss()
        watcher = DismissWatcher()
        self.assertTrue(watcher.check(now=time.monotonic()))

    def test_같은_요청_중복_처리_안_됨(self):
        request_dismiss()
        watcher = DismissWatcher()
        watcher.check(now=time.monotonic())   # 첫 번째 — True
        result = watcher.check(now=time.monotonic())  # 두 번째 — False
        self.assertFalse(result)

    def test_만료된_요청_무시(self):
        # 1시간 전 타임스탬프 기록
        Path(self._tmp.name).write_text(str(time.time() - DISMISS_SEC - 1))
        watcher = DismissWatcher()
        self.assertFalse(watcher.check(now=time.monotonic()))


# ── is_dismiss_text 테스트 ────────────────────────────────────────────────────

class TestIsDismissText(unittest.TestCase):

    def test_괜찮아_감지(self):
        self.assertTrue(is_dismiss_text("아 괜찮아요"))

    def test_알겠어_감지(self):
        self.assertTrue(is_dismiss_text("알겠습니다"))

    def test_됐어_감지(self):
        self.assertTrue(is_dismiss_text("됐어 그만해"))

    def test_무관한_텍스트_미감지(self):
        self.assertFalse(is_dismiss_text("물 가져다줘"))
        self.assertFalse(is_dismiss_text("집중 모드로 바꿔줘"))


if __name__ == "__main__":
    unittest.main()
