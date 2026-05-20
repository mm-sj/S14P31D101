"""거북목/졸음 트리거 정책 — 시계열 누적·회복·쿨다운 관리.

PostureEngine이 매 프레임 반환하는 main_status 스트림을 받아서
30분 누적 → 알림 단계(1/2/3) 판정.

설계 문서: embedded/docs/282_posture_주기전송_size3d_구현계획.md §8
설정 파일: embedded/config/posture_thresholds.yaml
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

try:
    import yaml
    _YAML_AVAILABLE = True
except ImportError:
    _YAML_AVAILABLE = False

_CONFIG_PATH = Path(__file__).parent.parent.parent / "config" / "posture_thresholds.yaml"


def _load_config(path: Optional[Path] = None) -> dict:
    """설정 파일 로드. 파일 없거나 yaml 미설치 시 기본값 반환."""
    target = path or _CONFIG_PATH
    if not _YAML_AVAILABLE or not target.exists():
        return {}
    with open(target, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _build_defaults(cfg: dict) -> dict:
    """config dict에서 트리거 파라미터 추출. 누락된 키는 기본값으로."""
    t = cfg.get("trigger", {})
    return {
        "alert_threshold_sec": t.get("alert_threshold_sec", 30 * 60),
        "recovery_sec":        t.get("recovery_sec", 60.0),
        "cooldown_sec":        {int(k): v for k, v in t.get("cooldown_sec", {1: 1200, 2: 1800, 3: 1800}).items()},
        "dismiss_sec":         t.get("dismiss_sec", 60 * 60),
        "bad_statuses":        frozenset(t.get("bad_statuses", ["turtle_neck", "warning", "posture_lean"])),
        "max_gap_sec":         t.get("max_gap_sec", 5.0),
        "messages":            {int(k): v for k, v in cfg.get("alert_messages", {}).items()},
    }


_cfg = _build_defaults(_load_config())

# 모듈 레벨 상수 (테스트·외부 참조용)
BAD_STATUSES        = _cfg["bad_statuses"]
ALERT_THRESHOLD_SEC = _cfg["alert_threshold_sec"]
RECOVERY_SEC        = _cfg["recovery_sec"]
COOLDOWN_SEC        = _cfg["cooldown_sec"]
DISMISS_SEC         = _cfg["dismiss_sec"]
MAX_GAP_SEC         = _cfg["max_gap_sec"]
_MESSAGES           = _cfg["messages"] or {
    1: "자세가 안 좋아 보여요. 잠깐 스트레칭 해보는 건 어떨까요?",
    2: "거북목 자세가 오래 지속되고 있어요. 도움을 드릴게요.",
    3: "자세를 바르게 해주세요. 목 건강이 중요합니다.",
}


DROWSY_WARN_SEC = 3.0    # 눈 감김 지속 → 경고 (2026-05-21 D-Day: 10→3 단축)
DROWSY_FIRE_SEC = 3.0    # 경고 후 추가 누적 → tap 트리거 (총 6초)
DROWSY_COOLDOWN_SEC = 300.0  # tap 트리거 후 추가 발사 차단 (5분) — 시연용 큐 쌓임 방지
_DROWSY_MESSAGES = {
    "warn": "졸리시면 잠깐 스트레칭 해보세요!",
    "fire": "졸음이 감지되었어요. 책상을 두드릴게요!",
}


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
        policy = TriggerPolicy(config_path=Path("config/posture_thresholds_test.yaml"))
        ...
        event = policy.update(result.main_status, time.monotonic())
        if event:
            handle_alert(event)

    쿨다운 중에도 감지·누적은 계속된다. "알림만" 비활성화.
    """

    def __init__(self, config_path: Optional[Path] = None) -> None:
        cfg = _build_defaults(_load_config(config_path)) if config_path else _cfg
        self._alert_threshold_sec: float = cfg["alert_threshold_sec"]
        self._recovery_sec: float        = cfg["recovery_sec"]
        self._cooldown_sec: dict         = cfg["cooldown_sec"]
        self._dismiss_sec: float         = cfg["dismiss_sec"]
        self._bad_statuses: frozenset    = cfg["bad_statuses"]
        self._max_gap_sec: float         = cfg["max_gap_sec"]
        self._messages: dict             = cfg["messages"] or {
            1: "자세가 안 좋아 보여요. 잠깐 스트레칭 해보는 건 어떨까요?",
            2: "거북목 자세가 오래 지속되고 있어요. 도움을 드릴게요.",
            3: "자세를 바르게 해주세요. 목 건강이 중요합니다.",
        }

        self._accumulated_bad_sec: float = 0.0
        self._last_bad_time: Optional[float] = None   # 직전 bad 프레임 시각 (구간 계산용)
        self._recovery_start: Optional[float] = None  # 정상 복귀 시작 시각
        self._alert_level: int = 1
        self._last_alert_time: float = 0.0
        self._dismissed_until: float = 0.0

        # ── 졸음 감지 상태 ─────────────────────────────────────────────
        self._drowsy_closed_sec: float = 0.0       # 눈 감김 누적 시간
        self._drowsy_last_closed_time: Optional[float] = None
        self._drowsy_warned: bool = False           # 경고 상태 진입 여부
        self._drowsy_last_fire_time: Optional[float] = None  # 직전 fire 시각 (cooldown 기준)

    # ── 외부 인터페이스 ───────────────────────────────────────────────────

    def update(self, main_status: str, now: float, *, is_eyes_closed: bool = False) -> Optional[AlertEvent]:
        """매 프레임(또는 주기) 호출. 알림 발동 조건이 되면 AlertEvent 반환.

        졸음 감지가 자세 알림보다 우선: drowsy 이벤트가 있으면 즉시 반환.
        """
        drowsy_event = self._update_drowsy(is_eyes_closed, now)
        if drowsy_event is not None:
            return drowsy_event

        if main_status in self._bad_statuses:
            return self._on_bad(now)
        else:
            self._on_normal(now)
            return None

    def dismiss(self, now: float) -> None:
        """"괜찮아" 발화 시 호출 — dismiss_sec 동안 알림 비활성화."""
        self._dismissed_until = now + self._dismiss_sec

    def reset(self) -> None:
        """테스트·수동 리셋용."""
        self.__init__()

    # ── 졸음 감지 ──────────────────────────────────────────────────────

    def _update_drowsy(self, is_eyes_closed: bool, now: float) -> Optional[AlertEvent]:
        """눈 감김 누적 → WARN 경고 → FIRE tap 트리거. fire 후 COOLDOWN_SEC 동안 추가 발사 차단."""
        # cooldown 중이면 누적/발사 모두 무시
        if (self._drowsy_last_fire_time is not None
                and now - self._drowsy_last_fire_time < DROWSY_COOLDOWN_SEC):
            return None

        if is_eyes_closed:
            if self._drowsy_last_closed_time is not None:
                elapsed = now - self._drowsy_last_closed_time
                if elapsed < self._max_gap_sec:
                    self._drowsy_closed_sec += elapsed
            self._drowsy_last_closed_time = now

            if not self._drowsy_warned and self._drowsy_closed_sec >= DROWSY_WARN_SEC:
                self._drowsy_warned = True
                return AlertEvent(
                    level=1,
                    reason="drowsy",
                    message=_DROWSY_MESSAGES["warn"],
                )

            if self._drowsy_warned and self._drowsy_closed_sec >= DROWSY_WARN_SEC + DROWSY_FIRE_SEC:
                self._drowsy_closed_sec = 0.0
                self._drowsy_warned = False
                self._drowsy_last_fire_time = now  # cooldown 시작
                return AlertEvent(
                    level=2,
                    reason="drowsy",
                    message=_DROWSY_MESSAGES["fire"],
                )
        else:
            self._drowsy_closed_sec = 0.0
            self._drowsy_last_closed_time = None
            self._drowsy_warned = False

        return None

    # ── 내부 상태 전이 ────────────────────────────────────────────────────

    def _on_bad(self, now: float) -> Optional[AlertEvent]:
        """나쁜 자세 프레임 처리."""
        self._recovery_start = None

        if self._last_bad_time is not None:
            elapsed = now - self._last_bad_time
            if elapsed < self._max_gap_sec:
                self._accumulated_bad_sec += elapsed
        self._last_bad_time = now

        if self._accumulated_bad_sec >= self._alert_threshold_sec:
            if now > self._dismissed_until and self._cooldown_expired(now):
                return self._fire_alert(now)

        return None

    def _on_normal(self, now: float) -> None:
        """정상 자세 프레임 처리."""
        self._last_bad_time = None

        if self._recovery_start is None:
            self._recovery_start = now

        if now - self._recovery_start >= self._recovery_sec:
            self._accumulated_bad_sec = 0.0
            self._alert_level = 1
            self._recovery_start = None

    def _cooldown_expired(self, now: float) -> bool:
        cooldown = self._cooldown_sec.get(self._alert_level, 30 * 60)
        return now - self._last_alert_time >= cooldown

    def _fire_alert(self, now: float) -> AlertEvent:
        level = self._alert_level
        self._last_alert_time = now
        self._accumulated_bad_sec = 0.0
        self._alert_level = min(self._alert_level + 1, 3)

        return AlertEvent(
            level=level,
            reason="neck_alert",
            message=self._messages.get(level, "자세를 확인해주세요."),
        )

    # ── 디버그용 ─────────────────────────────────────────────────────────

    @property
    def accumulated_min(self) -> float:
        return round(self._accumulated_bad_sec / 60, 1)
