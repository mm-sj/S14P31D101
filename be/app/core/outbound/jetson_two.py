"""2호기 (Robot Jetson) 통신 인터페이스.

BE → 2호기 방향 메시지의 의도를 명확히 나타내는 래퍼.
실제 WS 전송 / 연결 관리는 `app.core.jetson_bridge` 가 담당하고,
이 모듈은 그 위에 의도(intent) 레이어를 제공한다 (e.g. `send_command`,
`send_estop` 등).

2호기 책임: ACT 정책 실행, 듀얼암 서보 제어, D456 Top 카메라.
"""
from __future__ import annotations

from app.core import jetson_bridge


async def send_command(message: dict) -> bool:
    """2호기 로봇 서버로 명령 전송 (pick_and_place / mode_switch 등)."""
    return await jetson_bridge.send_message(message)


async def send_estop(reason: str = "Web UI Button") -> bool:
    """긴급 정지 명령 — 2호기가 받으면 즉시 동작 중단.

    FE useJabisWebSocket 이 data.eStopped(camelCase) 로 게이팅하고
    server.py broadcast 가 raw relay 되므로 sender 에서 camelCase 로 박아둠.
    """
    return await jetson_bridge.send_message({
        "type": "e_stop",
        "data": {"eStopped": True, "reason": reason},
    })


async def send_estop_resume() -> bool:
    """긴급 정지 해제."""
    return await jetson_bridge.send_message({
        "type": "e_stop_resume",
        "data": {"eStopped": False},
    })
