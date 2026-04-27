"""음성 모듈 상태머신 (threading 기반).

음성 처리의 4가지 상태(IDLE / WAKE / LISTENING / RESPONDING) 사이 전이를 관리하고,
상태 변경 이벤트를 다른 모듈(VAD, Whisper, TTS 등)에 전달합니다.

설계는 mode/state.py 패턴을 따릅니다:
- threading.Lock으로 전이 보호
- 콜백은 lock 밖에서 호출 (재진입 방지)
- 한 구독자의 예외가 다른 구독자에게 전파되지 않음

상태 정의:
- IDLE      : 대기. Sherpa 키워드 감지만 동작
- WAKE      : 웨이크워드 감지됨. VAD 켜짐, 발화 시작 대기
- LISTENING : 발화 진행 중. VAD가 청크 수집
- RESPONDING: 2호기 응답 처리 중. TTS 출력. STT 차단(echo 방지)
"""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from enum import Enum

logger = logging.getLogger("voice.state")


class VoiceState(Enum):
    IDLE = "idle"
    WAKE = "wake"
    LISTENING = "listening"
    RESPONDING = "responding"


StateChangeCallback = Callable[[VoiceState, VoiceState], None]


class VoiceStateMachine:
    """음성 상태머신.

    동시성 메모:
    - transition()은 lock으로 보호되지만, 구독자 콜백은 lock '밖'에서 호출됩니다.
      콜백 안에서 다시 transition()을 부를 수 있도록 하기 위함입니다(재진입 데드락 방지).
    - current 프로퍼티는 lock 없이 읽어도 됩니다(단일 참조 읽기는 원자적).
    """

    def __init__(self) -> None:
        self._state: VoiceState = VoiceState.IDLE
        self._lock: threading.Lock = threading.Lock()
        self._subscribers: list[StateChangeCallback] = []

    @property
    def current(self) -> VoiceState:
        return self._state

    def transition(self, to: VoiceState) -> None:
        """상태 전이를 시도합니다. 같은 상태로의 전이는 무시됩니다."""
        with self._lock:
            if self._state == to:
                return
            old = self._state
            self._state = to
            logger.info("voice state: %s -> %s", old.value, to.value)
            subs = list(self._subscribers)

        for cb in subs:
            try:
                cb(old, to)
            except Exception:
                logger.exception("state change subscriber error in %s", cb)

    def subscribe(self, callback: StateChangeCallback) -> None:
        """상태 변경 콜백을 등록합니다.

        콜백은 (old_state, new_state)를 받는 동기 함수여야 합니다.
        콜백 안에서 무거운 작업을 하지 마세요(다른 구독자 호출이 지연됩니다).
        """
        self._subscribers.append(callback)
