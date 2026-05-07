"""자세 알림 dismiss IPC — 파일 기반 프로세스 간 신호 전달.

coordinator(음성 파이프라인) → vision_to_server(자세 감지) 단방향.
같은 1호기 Jetson에서 두 프로세스가 동시에 실행되는 구조에서만 유효.

사용
----
    # coordinator 측 ("괜찮아" 등 감지 시)
    from vision.posture.dismiss_ipc import is_dismiss_text, request_dismiss
    if is_dismiss_text(text):
        request_dismiss()

    # vision_to_server 측 (posture loop 내)
    from vision.posture.dismiss_ipc import DismissWatcher
    watcher = DismissWatcher()
    ...
    if watcher.check(now):
        policy.dismiss(now)
"""

from __future__ import annotations

import time
from pathlib import Path

DISMISS_FILE = Path("/tmp/jabis_posture_dismiss")
DISMISS_SEC = 60 * 60  # "괜찮아" 발화 후 비활성화 시간 (1시간)

# 자세 알림 dismiss로 인식할 표현들
# — "됐어/됐어요" 계열, "괜찮아/괜찮아요" 계열, "알겠어/알겠습니다" 계열,
#   "그만/그만해" 계열, "신경꺼/신경쓰지마" 계열 포함
DISMISS_KEYWORDS: frozenset[str] = frozenset({
    "괜찮아", "괜찮아요", "괜찮습니다", "괜찮아요",
    "알겠어", "알겠어요", "알겠습니다",
    "됐어", "됐어요", "됐습니다",
    "그만해", "그만해요", "그만", "그만하세요",
    "신경꺼", "신경꺼요", "신경쓰지마", "신경쓰지마요",
    "알아", "알아요", "알았어", "알았어요", "알았습니다",
})


def is_dismiss_text(text: str) -> bool:
    """STT 텍스트가 dismiss 의도인지 확인. 부분 포함 매칭."""
    text = text.strip()
    return any(kw in text for kw in DISMISS_KEYWORDS)


def request_dismiss() -> None:
    """coordinator 측 — dismiss 요청. 현재 wall-clock 타임스탬프를 파일에 기록."""
    try:
        DISMISS_FILE.write_text(str(time.time()))
    except Exception:
        pass  # 파일 쓰기 실패는 무시 (TTS 정상 동작 방해 안 함)


class DismissWatcher:
    """vision_to_server 측 — posture loop에서 새 dismiss 요청을 감지해 1회만 적용."""

    def __init__(self) -> None:
        self._last_seen_ts: float = 0.0  # 마지막으로 처리한 dismiss 요청 타임스탬프

    def check(self, now: float) -> bool:
        """새 dismiss 요청이 있으면 True. 같은 요청에 중복 반응하지 않음."""
        try:
            written_at = float(DISMISS_FILE.read_text())
        except Exception:
            return False

        # 이미 처리한 요청이거나 1시간 만료된 요청이면 무시
        if written_at == self._last_seen_ts:
            return False
        if time.time() - written_at >= DISMISS_SEC:
            return False

        self._last_seen_ts = written_at
        return True
