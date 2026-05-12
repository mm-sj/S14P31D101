"""FE 대시보드 (웹 브라우저) 브로드캐스트 인터페이스.

BE → FE 방향 메시지의 의도를 명확히 나타내는 래퍼.
실제 전송은 `app.core.jetson_bridge.broadcast_to_fe` 가 `/ws` 에 연결된
모든 FE 클라이언트(여러 탭/창)에 push.

FE 책임: 사용자에게 보여줄 정보 (대시보드, 알림, 로그, 상태).
"""
from __future__ import annotations

from app.core import jetson_bridge


async def broadcast_estop(estopped: bool) -> None:
    """E-Stop 상태 변경을 FE 에 브로드캐스트."""
    await jetson_bridge.broadcast_to_fe({
        "type": "e_stop",
        "data": {"eStopped": estopped},
    })


async def broadcast_notification(message: str) -> None:
    """알림 메시지를 FE 에 브로드캐스트 (토스트 / 모달 등 표시용)."""
    await jetson_bridge.broadcast_to_fe({
        "type": "notification",
        "message": message,
    })


async def broadcast_log(level: str, message: str) -> None:
    """시스템 로그를 FE 에 브로드캐스트.

    level: "info" | "warning" | "error" | "critical"
    """
    await jetson_bridge.broadcast_to_fe({
        "type": "log",
        "data": {"level": level, "message": message},
    })
