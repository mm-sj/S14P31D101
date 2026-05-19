"""1호기 (Perception Jetson) 통신 인터페이스.

BE → 1호기 방향 메시지의 의도를 명확히 나타내는 래퍼.
실제 전송은 `app.api.ws.broadcast_to_devices` 가 `/ws/device` 에 연결된
1호기 BeWsClient 들에게 push.

1호기 책임: LCD 디스플레이, 음성 파이프라인, D405 자세 감지.
이 모듈에는 그 중 BE 가 트리거해야 하는 동작들만 노출.
"""
from __future__ import annotations

import json

from app.api.ws import broadcast_to_devices


async def show_estop(reason: str = "Web UI Button") -> None:
    """LCD 에 E-Stop 화면 표시 (빨간 헤더 + E-STOP)."""
    await broadcast_to_devices(json.dumps({
        "type": "e_stop",
        "data": {"eStopped": True, "reason": reason},
    }))


async def hide_estop() -> None:
    """LCD 정상 화면으로 복귀."""
    await broadcast_to_devices(json.dumps({
        "type": "e_stop_resume",
        "data": {"eStopped": False},
    }))


async def push_mode_change(mode: str) -> None:
    """모드 전환을 1호기로 전파.

    FE 클릭으로 mode_switch가 일어났을 때 1호기 MODE_STATE가 동기되지 않아
    vision_to_server.py 의 focus 가드(자세 알림/졸음 tap/posture push)가
    통과 안 되던 결함을 메우는 채널.

    mode 허용값: VALID_MODES = {idle, focus, outing, movie, game}.
    수신측은 embedded/network/be_ws_client.py 의 on_mode_change 콜백.
    """
    await broadcast_to_devices(json.dumps({
        "type": "mode_change",
        "data": {"mode": mode},
    }))
