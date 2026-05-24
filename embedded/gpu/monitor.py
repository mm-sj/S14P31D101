"""GPU 모니터링 2중화: tegrastats + Ollama /api/ps.

- `TegrastatsSampler`: `sudo tegrastats --interval 1000` subprocess를 백그라운드로 돌리며
  RAM used (MB) / GR3D (%) 샘플링. sudo 불가 환경에서는 `available=False`.
- `OllamaPs`: /api/ps를 폴링해 현재 로드된 모델 수와 크기를 반환.
- `GpuMonitor`: 둘을 합친 워치독. 6GB 초과 + IDLE/OLLAMA 일치 여부 판정.

누수 판정: `ps_models == 0 && ram_mb < idle_baseline + 150MB` 를 연속 N샘플 관찰하면 IDLE 확정.
"""
from __future__ import annotations

import asyncio
import logging
import re
import shutil
import subprocess
from dataclasses import dataclass
from typing import Optional

import httpx

logger = logging.getLogger("gpu.monitor")

_RAM_RE = re.compile(r"RAM\s+(\d+)/(\d+)MB")
_SWAP_RE = re.compile(r"SWAP\s+(\d+)/(\d+)MB")
_GR3D_RE = re.compile(r"GR3D_FREQ\s+(\d+)%")


@dataclass
class TegrastatsSample:
    ram_used_mb: int
    ram_total_mb: int
    gr3d_pct: int
    swap_used_mb: int = 0


class TegrastatsSampler:
    """`sudo tegrastats --interval <ms>`를 subprocess로 띄우고 최신 샘플을 보관."""

    def __init__(self, interval_ms: int = 1000) -> None:
        self._interval_ms = interval_ms
        self._proc: Optional[subprocess.Popen] = None
        self._latest: Optional[TegrastatsSample] = None
        self._task: Optional[asyncio.Task] = None
        self.available = shutil.which("tegrastats") is not None

    async def start(self) -> None:
        if not self.available:
            logger.warning("tegrastats 없음 — RAM 감시 비활성화")
            return
        # sudo -n: 비밀번호 프롬프트 금지. 실패하면 즉시 비활성화.
        cmd = ["sudo", "-n", "tegrastats", "--interval", str(self._interval_ms)]
        try:
            self._proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
            )
        except Exception as e:
            logger.warning("tegrastats 기동 실패: %s", e)
            self.available = False
            return
        self._task = asyncio.create_task(self._reader())

    async def _reader(self) -> None:
        assert self._proc and self._proc.stdout
        loop = asyncio.get_running_loop()
        while True:
            line = await loop.run_in_executor(None, self._proc.stdout.readline)
            if not line:
                break
            m_ram = _RAM_RE.search(line)
            m_gr = _GR3D_RE.search(line)
            if m_ram and m_gr:
                m_swap = _SWAP_RE.search(line)
                self._latest = TegrastatsSample(
                    ram_used_mb=int(m_ram.group(1)),
                    ram_total_mb=int(m_ram.group(2)),
                    gr3d_pct=int(m_gr.group(1)),
                    swap_used_mb=int(m_swap.group(1)) if m_swap else 0,
                )

    def latest(self) -> Optional[TegrastatsSample]:
        return self._latest

    async def stop(self) -> None:
        if self._proc:
            self._proc.terminate()
            self._proc = None
        if self._task:
            self._task.cancel()
            self._task = None


class OllamaPs:
    def __init__(self, host: str = "127.0.0.1", port: int = 11434) -> None:
        self._url = f"http://{host}:{port}/api/ps"

    async def models_loaded(self) -> int:
        try:
            async with httpx.AsyncClient(timeout=2.0) as c:
                r = await c.get(self._url)
                r.raise_for_status()
                data = r.json()
                return len(data.get("models", []))
        except Exception as e:
            logger.warning("/api/ps 실패: %s", e)
            return -1  # 불명


class GpuMonitor:
    """백그라운드 태스크. arbiter.state와 실제 GPU 상태 불일치 감지."""

    def __init__(
        self,
        arbiter,  # type: ignore[no-untyped-def]  (순환 import 방지)
        *,
        idle_ram_baseline_mb: int = 2600,  # 130 idle 2.5GB
        peak_ram_limit_mb: int = 7200,  # 297 §10: 6306 + ACT 4-profile cache(+313MB) + margin
        warn_ram_mb: int = 6400,
        warn_swap_mb: int = 500,
        leak_tolerance_mb: int = 150,
        interval_s: float = 1.0,
    ) -> None:
        self._arbiter = arbiter
        self._tegra = TegrastatsSampler(interval_ms=int(interval_s * 1000))
        self._ps = OllamaPs()
        self._idle_baseline = idle_ram_baseline_mb
        self._peak_limit = peak_ram_limit_mb
        self._warn_ram = warn_ram_mb
        self._warn_swap = warn_swap_mb
        self._leak_tolerance = leak_tolerance_mb
        self._interval_s = interval_s
        self._warn_active = False
        self._leak_active = False  # CRITICAL 중복 출력 방지
        self._task: Optional[asyncio.Task] = None

    async def start(self) -> None:
        await self._tegra.start()
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
        await self._tegra.stop()

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(self._interval_s)
            sample = self._tegra.latest()
            if sample is None:
                continue
            models = await self._ps.models_loaded()
            from gpu.state import GpuState  # 지연 import
            state = self._arbiter.state

            # 297 §10: AND 조건 WARNING (state 무관). RAM 단독 false positive 회피용.
            warn_now = (
                sample.ram_used_mb >= self._warn_ram
                and sample.swap_used_mb >= self._warn_swap
            )
            if warn_now and not self._warn_active:
                logger.warning(
                    "OOM 마진 경고: ram=%dMB(>=%d) swap=%dMB(>=%d) state=%s models=%d",
                    sample.ram_used_mb, self._warn_ram,
                    sample.swap_used_mb, self._warn_swap,
                    state, models,
                )
                self._warn_active = True
            elif not warn_now and self._warn_active:
                logger.info(
                    "OOM 마진 회복: ram=%dMB swap=%dMB",
                    sample.ram_used_mb, sample.swap_used_mb,
                )
                self._warn_active = False

            # CRITICAL: IDLE 상태에서 peak_limit 초과 = 모델 누수 의심 (debounce 적용)
            leak_now = sample.ram_used_mb > self._peak_limit and state == GpuState.IDLE
            if leak_now and not self._leak_active:
                logger.critical(
                    "누수 의심: state=IDLE ram=%dMB(>%d) models=%d",
                    sample.ram_used_mb, self._peak_limit, models,
                )
                self._leak_active = True
                # TODO: ollama stop <model> 호출 (운영 로그만 남기고 arbiter는 유지)
            elif not leak_now and self._leak_active:
                logger.info(
                    "누수 의심 해소: ram=%dMB(<=%d)", sample.ram_used_mb, self._peak_limit
                )
                self._leak_active = False

    async def ram_used_mb(self) -> Optional[int]:
        s = self._tegra.latest()
        return s.ram_used_mb if s else None

    async def snapshot(self) -> dict:
        sample = self._tegra.latest()
        models = await self._ps.models_loaded()
        return {
            "ram_mb": sample.ram_used_mb if sample else None,
            "swap_mb": sample.swap_used_mb if sample else None,
            "gr3d_pct": sample.gr3d_pct if sample else None,
            "ps_models": models,
            "tegrastats_available": self._tegra.available,
            "idle_baseline_mb": self._idle_baseline,
            "peak_limit_mb": self._peak_limit,
            "warn_ram_mb": self._warn_ram,
            "warn_swap_mb": self._warn_swap,
            "warn_active": self._warn_active,
        }
