"""S14P31D101-136 완료 조건 실측 하네스.

실행 환경 전제:
  - Jetson Orin Nano 2호기 (aarch64)
  - GUI 종료(`sudo systemctl stop gdm3`)
  - Ollama 기동, override.conf 에 `OLLAMA_KEEP_ALIVE=0`
  - `scripts/run_acceptance_server.py` 가 127.0.0.1:9000 에서 실행 중
    (arbiter에 ActGpuProxy 자동 주입)
  - torch(cuda) 설치

비-Jetson 환경에서는 자동 skip.

**OllamaReasoner 비의존**: em에서 llm/reason.py·llm/prompt_*·llm/validation·mode/* 등이
제거되어(f2b9901 revert), 본 테스트는 Ollama `/api/chat` 을 httpx로 직접 호출한다.
fallback 판정은 HTTP 상태코드 기준 (200 아니면 경합/OOM 의심).

실행:
    .venv/bin/python -m unittest tests.gpu.test_acceptance -v
"""
from __future__ import annotations

import os
import platform
import shutil
import time
import unittest
from statistics import quantiles


OLLAMA_URL = "http://127.0.0.1:11434/api/chat"
SERVER_URL = "http://127.0.0.1:9000"
MODEL = "qwen2.5:7b-instruct-q4_K_M"


def _is_jetson() -> bool:
    if platform.machine() != "aarch64":
        return False
    if shutil.which("tegrastats") is None:
        return False
    if shutil.which("ollama") is None:
        return False
    return True


def _ollama_chat(prompt: str, timeout: float = 60.0) -> int:
    """Ollama /api/chat 직접 호출. HTTP 상태코드 반환. 200=정상, 그 외=경합/OOM 의심."""
    import httpx

    payload = {
        "model": MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "options": {"temperature": 0.1, "num_predict": 20},
    }
    try:
        r = httpx.post(OLLAMA_URL, json=payload, timeout=timeout)
        return r.status_code
    except Exception:
        return -1  # 네트워크/timeout


@unittest.skipUnless(_is_jetson(), "Jetson 2호기 전용")
class Acceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import httpx

        from gpu.client import GpuClient

        cls.gpu = GpuClient(host="127.0.0.1", port=9000)

        # 서버가 ActGpuProxy를 소유/주입 중인지 확인. test 프로세스에서는
        # 별도 ActGpuProxy를 만들지 않는다 — Jetson 공유 메모리에서 중복 할당되면
        # Ollama 7B 로드가 OOM으로 실패한다(a06a1b4 참고).
        r = httpx.get(f"{SERVER_URL}/gpu/status", timeout=3.0).json()
        assert r.get("state") in ("IDLE", "ACT_RUNNING", "OLLAMA_RUNNING"), (
            f"서버가 정상 응답하지 않음: {r!r}. run_acceptance_server.py 기동 확인."
        )

    def test_00_smoke_keep_alive_zero(self):
        """131 override.conf 가 적용됐는지. 아니면 누수 테스트 의미 없음."""
        out = os.popen("systemctl show ollama -p Environment").read()
        self.assertIn("OLLAMA_KEEP_ALIVE=0", out, f"KEEP_ALIVE=0 미설정: {out!r}")

    def test_10_gpu_no_conflict_under_load(self):
        """서버 ActGpuProxy 상주 중 Ollama 20회 호출 — HTTP 500/timeout 0건.

        arbiter 경로: GpuClient.session → 서버 arbiter → ACT.pause(empty_cache)
        → Ollama 호출 성공 → release → ACT.resume. 경합이 있으면 Ollama 가
        OOM으로 500 반환.
        """
        failures = 0
        for _ in range(20):
            with self.gpu.session("ollama", timeout_s=3.0):
                status = _ollama_chat("컵 치워줘")
            if status != 200:
                failures += 1
        self.assertEqual(failures, 0, f"fail {failures}/20 — GPU 경합 의심")

    def test_20_transition_under_3s_p99(self):
        """acquire+release 전이 100회의 P99 < 3000ms (순수 arbiter 전이 시간)."""
        durations_ms = []
        for _ in range(100):
            t0 = time.monotonic()
            self.gpu.acquire("ollama", timeout_s=3.0)
            self.gpu.release("ollama")
            durations_ms.append((time.monotonic() - t0) * 1000)
        p99 = quantiles(durations_ms, n=100)[-1]
        p50 = sorted(durations_ms)[len(durations_ms) // 2]
        print(f"[136] transition p50={p50:.1f}ms p99={p99:.1f}ms")
        self.assertLess(p99, 3000, f"P99 {p99:.1f}ms ≥ 3000ms")

    def test_30_no_memory_leak_over_100_cycles(self):
        """100 cycle 후 idle 복귀 시 RAM 증가 < 150 MB."""
        import httpx

        def ram_mb() -> int:
            r = httpx.get(f"{SERVER_URL}/gpu/status", timeout=2.0).json()
            return r.get("ram_mb") or 0

        time.sleep(10)
        baseline = ram_mb()
        self.assertGreater(baseline, 0, "tegrastats 샘플 없음 — sudo 권한 확인")
        for _ in range(100):
            with self.gpu.session("ollama", timeout_s=3.0):
                _ollama_chat("테스트")
        time.sleep(10)
        final = ram_mb()
        delta = final - baseline
        print(f"[136] leak check: baseline={baseline}MB final={final}MB Δ={delta}MB")
        self.assertLess(delta, 150, f"RAM 누수 의심: Δ={delta}MB")


if __name__ == "__main__":
    unittest.main()
