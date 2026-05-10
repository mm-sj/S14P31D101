"""Jabis 모드 전환 상태.

4개 모드(focus/outing/movie/game)를 관리한다. 키워드 매칭(139 Tier1)과
LLM reason 결과의 action=mode_switch 양쪽이 업데이트 주체가 될 수 있다.
업데이트 시 구독자에게 (old, new, source)를 통보한다.
"""

from __future__ import annotations

import threading
from collections.abc import Callable

VALID_MODES = frozenset({"idle", "focus", "outing", "movie", "game"})
DEFAULT_MODE = "idle"

ModeListener = Callable[[str, str, str], None]


class ModeState:
    """모드 전환 상태 + 구독 패턴."""

    def __init__(self, initial: str = DEFAULT_MODE) -> None:
        if initial not in VALID_MODES:
            raise ValueError(f"invalid initial mode: {initial!r}")
        self._mode = initial
        self._lock = threading.Lock()
        self._listeners: list[ModeListener] = []

    def get(self) -> str:
        with self._lock:
            return self._mode

    def set(self, new_mode: str, source: str) -> bool:
        """모드를 설정한다.

        Returns:
            실제로 변경됐으면 True, 같은 모드였으면 False.
        Raises:
            ValueError: new_mode가 VALID_MODES에 없을 때.
        """
        if new_mode not in VALID_MODES:
            raise ValueError(f"invalid mode: {new_mode!r}")

        with self._lock:
            if self._mode == new_mode:
                return False
            old = self._mode
            self._mode = new_mode
            # 구독자 스냅샷을 락 안에서 떠두고, 호출은 락 해제 후 수행한다.
            # 리스너가 set()을 다시 호출해도 deadlock에 걸리지 않게 하기 위함.
            listeners = list(self._listeners)

        for fn in listeners:
            try:
                fn(old, new_mode, source)
            except Exception as e:
                print(f"[mode.state] listener {getattr(fn, '__name__', fn)!r} 예외: {e}")
        return True

    def subscribe(self, listener: ModeListener) -> None:
        with self._lock:
            self._listeners.append(listener)

    def unsubscribe(self, listener: ModeListener) -> None:
        with self._lock:
            try:
                self._listeners.remove(listener)
            except ValueError:
                pass


MODE_STATE = ModeState()
"""모듈 레벨 공용 싱글톤. router/ws_publisher/coordinator가 공통 사용."""
