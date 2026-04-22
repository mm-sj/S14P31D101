"""ActRuntime Protocol.

실 ACT 정책 브링업 티켓에서 이 Protocol을 구현한 클래스를 만들어 드롭인 교체한다.
136은 `act_proxy.ActGpuProxy`로 "GPU 점유/해제" 의미만 재현해 완료조건을 실측한다.
"""
from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class ActRuntime(Protocol):
    """ACT 정책 추론 루프의 pause/resume 인터페이스.

    pause(): GPU 상주 텐서를 해제하고 추론 루프를 정지.
             반환 시점에 torch.cuda.empty_cache()까지 완료되어 있어야 한다.
    resume(): pause 이전 상태로 복귀. 체크포인트 재로드가 필요하면 여기서 수행.
    is_running(): 추론 루프가 도는 중이면 True.
    """

    def pause(self) -> None: ...
    def resume(self) -> None: ...
    def is_running(self) -> bool: ...
