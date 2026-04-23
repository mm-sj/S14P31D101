"""GPU 상태 Enum + 불변식.

상태 전이 허용 그래프:
    IDLE            ↔ ACT_RUNNING
    IDLE            ↔ OLLAMA_RUNNING
    ACT_RUNNING     ↔ OLLAMA_RUNNING   (반드시 IDLE 경유)

ACT_RUNNING ↔ OLLAMA_RUNNING 직접 전이는 금지 — IDLE를 항상 거쳐야 GPU 해제 검증
(torch.cuda.empty_cache + /api/ps 0개)이 누락되지 않는다.
"""
from __future__ import annotations

from enum import Enum


class GpuState(str, Enum):
    IDLE = "IDLE"
    ACT_RUNNING = "ACT_RUNNING"
    OLLAMA_RUNNING = "OLLAMA_RUNNING"


class StateTransitionError(RuntimeError):
    """금지된 전이 요청 (예: ACT_RUNNING → OLLAMA_RUNNING 직접)."""


_ALLOWED: dict[GpuState, frozenset[GpuState]] = {
    GpuState.IDLE: frozenset({GpuState.ACT_RUNNING, GpuState.OLLAMA_RUNNING}),
    GpuState.ACT_RUNNING: frozenset({GpuState.IDLE}),
    GpuState.OLLAMA_RUNNING: frozenset({GpuState.IDLE}),
}


def assert_transition(current: GpuState, target: GpuState) -> None:
    if target == current:
        return
    if target not in _ALLOWED[current]:
        raise StateTransitionError(f"금지된 전이: {current.value} → {target.value}")
