"""거북목/졸음 트리거 정책 — 시계열 누적·회복·쿨다운 관리.

PostureEngine이 매 프레임 반환하는 main_status 스트림을 받아서
30분 누적 → 알림 단계(1/2/3) 판정.

설계 문서: embedded/docs/282_posture_주기전송_size3d_구현계획.md §8
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

# 나쁜 자세로 분류되는 상태들
BAD_STATUSES = {"turtle_neck", "warning", "posture_lean"}

# 알림 발동 누적 시간 (30분)
ALERT_THRESHOLD_SEC = 30 * 60

# 정상 자세 유지 시 누적 리셋 기준 (1분)
RECOVERY_SEC = 60.0

# 단계별 쿨다운: 1단계 20분, 2단계+ 30분
COOLDOWN_SEC = {1: 20 * 60, 2: 30 * 60, 3: 30 * 60}

# "괜찮아" 발화 시 비활성화 시간 (1시간)
DISMISS_SEC = 60 * 60


@dataclass
class AlertEvent:
    level: int          # 1=음성만, 2=물병밀기, 3=반복
    reason: str         # "neck_alert" | "drowsy"
    message: str = ""   # TTS에 넘길 텍스트


class TriggerPolicy:
    """main_status 스트림 → 30분 누적 → AlertEvent 반환.

    사용 예
    -------
        policy = TriggerPolicy()
        ...
        event = policy.update(result.main_status, time.monotonic())
        if event:
            handle_alert(event)

    쿨다운 중에도 감지·누적은 계속된다. "알림만" 비활성화.
    """

    def __init__(self) -> None:
        self._accumulated_bad_sec: float = 0.0
        self._last_bad_time: Optional[float] = None   # 직전 bad 프레임 시각 (구간 계산용)
        self._recovery_start: Optional[float] = None  # 정상 복귀 시작 시각
        self._alert_level: int = 1
        self._last_alert_time: float = 0.0
        self._dismissed_until: float = 0.0

    # ── 외부 인터페이스 ───────────────────────────────────────────────────

    def update(self, main_status: str, now: float) -> Optional[AlertEvent]:
        """매 프레임(또는 주기) 호출. 알림 발동 조건이 되면 AlertEvent 반환."""
        if main_status in BAD_STATUSES:
            return self._on_bad(now)
        else:
            self._on_normal(now)
            return None

    def dismiss(self, now: float) -> None:
        """"괜찮아" 발화 시 호출 — 1시간 알림 비활성화."""
        self._dismissed_until = now + DISMISS_SEC

    def reset(self) -> None:
        """테스트·수동 리셋용."""
        self.__init__()

    # ── 내부 상태 전이 ────────────────────────────────────────────────────

    def _on_bad(self, now: float) -> Optional[AlertEvent]:
        """나쁜 자세 프레임 처리."""
        # 정상 복귀 타이머 초기화 (1분 미만이면 회복으로 인정 안 함)
        self._recovery_start = None

        # 직전 bad 프레임과의 간격만큼 누적 (첫 프레임이면 0)
        if self._last_bad_time is not None:
            elapsed = now - self._last_bad_time
            # 5초 이상 공백은 연속성이 끊긴 것으로 간주 (카메라 손실 등)
            if elapsed < 5.0:
                self._accumulated_bad_sec += elapsed
        self._last_bad_time = now

        # 30분 누적 달성 + dismiss 미적용 + 쿨다운 끝났으면 알림
        if self._accumulated_bad_sec >= ALERT_THRESHOLD_SEC:
            if now > self._dismissed_until and self._cooldown_expired(now):
                return self._fire_alert(now)

        return None

    def _on_normal(self, now: float) -> None:
        """정상 자세 프레임 처리."""
        # bad 타이머 구간 종료
        self._last_bad_time = None

        # 회복 타이머 시작
        if self._recovery_start is None:
            self._recovery_start = now

        # 정상 1분 유지 → 누적 리셋
        if now - self._recovery_start >= RECOVERY_SEC:
            self._accumulated_bad_sec = 0.0
            self._alert_level = 1
            self._recovery_start = None  # 다음 정상 구간을 위해 초기화

    def _cooldown_expired(self, now: float) -> bool:
        """현재 단계의 쿨다운이 끝났는지 확인."""
        cooldown = COOLDOWN_SEC.get(self._alert_level, 30 * 60)
        return now - self._last_alert_time >= cooldown

    def _fire_alert(self, now: float) -> AlertEvent:
        """알림 발동 — 단계 기록 후 AlertEvent 반환."""
        level = self._alert_level
        self._last_alert_time = now
        self._accumulated_bad_sec = 0.0  # 다음 30분 누적 시작

        # 다음 호출을 위해 단계 올림 (3에서 더 이상 올리지 않음)
        self._alert_level = min(self._alert_level + 1, 3)

        messages = {
            1: "자세가 안 좋아 보여요. 잠깐 스트레칭 해보는 건 어떨까요?",
            2: "거북목 자세가 오래 지속되고 있어요. 도움을 드릴게요.",
            3: "자세를 바르게 해주세요. 목 건강이 중요합니다.",
        }
        return AlertEvent(
            level=level,
            reason="neck_alert",
            message=messages.get(level, "자세를 확인해주세요."),
        )

    # ── 디버그용 ─────────────────────────────────────────────────────────

    @property
    def accumulated_min(self) -> float:
        """현재 누적 나쁜 자세 시간 (분 단위, 디버그용)."""
        return round(self._accumulated_bad_sec / 60, 1)
