"""GpuArbiter 락 직렬화/타임아웃/전이 테스트.

실행:
    uv run python -m unittest tests.gpu.test_arbiter -v
"""
from __future__ import annotations

import time
import unittest

from gpu.arbiter import GpuArbiter
from gpu.state import GpuState


class Arbiter(unittest.IsolatedAsyncioTestCase):
    async def test_acquire_release_roundtrip(self):
        arb = GpuArbiter()
        self.assertEqual(arb.state, GpuState.IDLE)
        r = await arb.acquire("ollama", timeout_s=0.5)
        self.assertTrue(r.granted)
        self.assertEqual(r.state, GpuState.OLLAMA_RUNNING)
        await arb.release("ollama")
        self.assertEqual(arb.state, GpuState.IDLE)

    async def test_concurrent_acquire_serializes(self):
        arb = GpuArbiter()
        await arb.acquire("ollama", timeout_s=0.5)
        r2 = await arb.acquire("act", timeout_s=0.2)
        self.assertFalse(r2.granted)
        self.assertEqual(r2.holder, "ollama")
        await arb.release("ollama")

    async def test_acquire_after_release_succeeds(self):
        arb = GpuArbiter()
        r1 = await arb.acquire("ollama", timeout_s=0.5)
        self.assertTrue(r1.granted)
        await arb.release("ollama")
        r2 = await arb.acquire("act", timeout_s=0.5)
        self.assertTrue(r2.granted)
        self.assertEqual(r2.state, GpuState.ACT_RUNNING)
        await arb.release("act")

    async def test_release_wrong_holder_raises(self):
        arb = GpuArbiter()
        await arb.acquire("ollama", timeout_s=0.5)
        with self.assertRaises(RuntimeError):
            await arb.release("act")
        await arb.release("ollama")

    async def test_session_context_releases_on_exception(self):
        arb = GpuArbiter()
        with self.assertRaises(ValueError):
            async with arb.session("ollama", timeout_s=0.5):
                raise ValueError("boom")
        self.assertEqual(arb.state, GpuState.IDLE)

    async def test_transition_latency_under_100ms(self):
        """락 전이 오버헤드. 전환 3초 완료조건의 하한 확인."""
        arb = GpuArbiter()
        t0 = time.monotonic()
        await arb.acquire("ollama", timeout_s=0.5)
        await arb.release("ollama")
        elapsed_ms = (time.monotonic() - t0) * 1000
        self.assertLess(elapsed_ms, 100, f"오버헤드 과다: {elapsed_ms:.1f}ms")

    async def test_act_runtime_pause_resume_on_ollama_acquire(self):
        """ActRuntime 훅: acquire("ollama") 시 pause, release 시 resume."""

        class FakeAct:
            def __init__(self):
                self.running = True
                self.pause_called = 0
                self.resume_called = 0

            def pause(self):
                self.pause_called += 1
                self.running = False

            def resume(self):
                self.resume_called += 1
                self.running = True

            def is_running(self):
                return self.running

        act = FakeAct()
        arb = GpuArbiter(act_runtime=act)
        await arb.acquire("ollama", timeout_s=0.5)
        self.assertEqual(act.pause_called, 1)
        self.assertFalse(act.running)
        await arb.release("ollama")
        self.assertEqual(act.resume_called, 1)
        self.assertTrue(act.running)

    async def test_act_runtime_skipped_when_not_running(self):
        """ACT가 이미 정지 중이면 acquire가 pause를 중복 호출하지 않는다."""

        class FakeAct:
            def __init__(self):
                self.pause_called = 0
                self.resume_called = 0

            def pause(self):
                self.pause_called += 1

            def resume(self):
                self.resume_called += 1

            def is_running(self):
                return False

        act = FakeAct()
        arb = GpuArbiter(act_runtime=act)
        await arb.acquire("ollama", timeout_s=0.5)
        self.assertEqual(act.pause_called, 0)
        await arb.release("ollama")
        self.assertEqual(act.resume_called, 1)


if __name__ == "__main__":
    unittest.main()
