"""2호기 로컬 GPU arbiter.

`network/server.py`의 lifespan에서 싱글턴으로 생성해 핸들러들이 공유한다.
외부(1호기)는 `gpu.client.GpuClient`를 통해서만 접근하며, 서버 내부에서는
`arbiter.acquire(who, ...)` 컨텍스트 매니저로 ACT 경로도 동일한 락을 거친다.

전환 3초 완료조건을 만족시키기 위해 acquire 내부에서 Ollama cold load를
**대기하지 않는다**. acquire는 "상태를 OLLAMA_RUNNING으로 올리고 락을 잡는 것"까지만.
실제 Ollama 호출은 1호기 OllamaReasoner가 담당하고, KEEP_ALIVE=0에 따라 자동 언로드.
release에서 `/api/ps` 0개를 verify — 이 단계는 3초 예산 바깥(release 이후 측정).
"""
from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Optional

from gpu.act_runtime import ActRuntime
from gpu.state import GpuState, assert_transition

logger = logging.getLogger("gpu.arbiter")


@dataclass
class AcquireResult:
    granted: bool
    state: GpuState
    holder: Optional[str]
    waited_ms: int


class GpuArbiter:
    """전이·락 담당. 모니터링/언로드 검증은 GpuMonitor가 담당.

    ActRuntime이 주입되면 acquire("ollama") 시점에 자동으로 pause() + empty_cache,
    release 시 resume() 호출. 실 ACT 브링업 전까지는 None으로 두고 Ollama 단독 중재만 수행.
    """

    def __init__(self, act_runtime: Optional[ActRuntime] = None) -> None:
        self._lock = asyncio.Lock()
        self._state: GpuState = GpuState.IDLE
        self._holder: Optional[str] = None
        self._acquired_at: float = 0.0
        self._act: Optional[ActRuntime] = act_runtime

    def set_act_runtime(self, act: Optional[ActRuntime]) -> None:
        """서버 기동 이후 ACT 브링업이 완료되면 런타임 시점에 주입."""
        self._act = act

    @property
    def state(self) -> GpuState:
        return self._state

    @property
    def holder(self) -> Optional[str]:
        return self._holder

    async def acquire(self, who: str, *, timeout_s: float = 3.0) -> AcquireResult:
        """who ∈ {"ollama","act"}. timeout 내 락 못 잡으면 granted=False."""
        if who not in ("ollama", "act"):
            raise ValueError(f"unknown who: {who!r}")
        target = GpuState.OLLAMA_RUNNING if who == "ollama" else GpuState.ACT_RUNNING
        t0 = time.monotonic()
        try:
            await asyncio.wait_for(self._lock.acquire(), timeout=timeout_s)
        except asyncio.TimeoutError:
            waited_ms = int((time.monotonic() - t0) * 1000)
            logger.warning(
                "acquire timeout who=%s holder=%s waited_ms=%d", who, self._holder, waited_ms
            )
            return AcquireResult(False, self._state, self._holder, waited_ms)

        # 락 획득 후 상태 전이
        try:
            assert_transition(self._state, target)
        except Exception:
            self._lock.release()
            raise
        self._state = target
        self._holder = who
        self._acquired_at = time.monotonic()

        # Ollama가 GPU를 받기 전에 ACT를 비워준다. pause 내부에서 empty_cache까지 완료.
        if who == "ollama" and self._act is not None and self._act.is_running():
            try:
                await asyncio.to_thread(self._act.pause)
            except Exception as e:
                logger.error("ActRuntime.pause 실패: %s", e)

        waited_ms = int((time.monotonic() - t0) * 1000)
        logger.info(
            "acquire granted who=%s state=%s waited_ms=%d", who, self._state.value, waited_ms
        )
        return AcquireResult(True, self._state, self._holder, waited_ms)

    async def release(self, who: str) -> GpuState:
        if self._holder != who:
            raise RuntimeError(f"release but holder={self._holder!r} != who={who!r}")
        held_ms = int((time.monotonic() - self._acquired_at) * 1000)
        assert_transition(self._state, GpuState.IDLE)
        self._state = GpuState.IDLE
        self._holder = None
        self._lock.release()

        # Ollama가 GPU를 비웠으므로 ACT 재개.
        if who == "ollama" and self._act is not None and not self._act.is_running():
            try:
                await asyncio.to_thread(self._act.resume)
            except Exception as e:
                logger.error("ActRuntime.resume 실패: %s", e)

        logger.info("release who=%s held_ms=%d", who, held_ms)
        return self._state

    @asynccontextmanager
    async def session(self, who: str, *, timeout_s: float = 3.0):
        """서버 내부 코드용 편의 컨텍스트 매니저."""
        result = await self.acquire(who, timeout_s=timeout_s)
        if not result.granted:
            raise TimeoutError(f"GPU acquire 실패 who={who} holder={result.holder}")
        try:
            yield result
        finally:
            await self.release(who)
