"""S14P31D101-136 완료 조건 실측 하네스.

실행 환경 전제:
  - Jetson Orin Nano 2호기 (aarch64)
  - GUI 종료(`sudo systemctl stop gdm3`)
  - Ollama 기동, override.conf 에 `OLLAMA_KEEP_ALIVE=0`
  - `network/server.py` 가 127.0.0.1:9000 에서 실행 중
  - torch(cuda) 설치

비-Jetson 환경에서는 자동 skip.

실행:
    uv run python -m unittest tests.gpu.test_acceptance -v
"""
from __future__ import annotations

import os
import platform
import shutil
import time
import unittest
from statistics import quantiles


def _is_jetson() -> bool:
    if platform.machine() != "aarch64":
        return False
    if shutil.which("tegrastats") is None:
        return False
    if shutil.which("ollama") is None:
        return False
    return True


@unittest.skipUnless(_is_jetson(), "Jetson 2호기 전용")
class Acceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from gpu.act_proxy import ActGpuProxy
        from gpu.client import GpuClient
        from llm.prompt_v3 import SYSTEM_PROMPT_V3
        from llm.reason import OllamaReasoner

        cls.gpu = GpuClient(host="127.0.0.1", port=9000)
        cls.reasoner = OllamaReasoner(
            host="127.0.0.1",
            system_prompt=SYSTEM_PROMPT_V3,
            gpu_client=cls.gpu,
        )
        cls.act = ActGpuProxy(ckpt_size_mb=600)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.act.pause()
        except Exception:
            pass

    def test_00_smoke_keep_alive_zero(self):
        """131 override.conf 가 적용됐는지. 아니면 누수 테스트 의미 없음."""
        out = os.popen("systemctl show ollama -p Environment").read()
        self.assertIn("OLLAMA_KEEP_ALIVE=0", out, f"KEEP_ALIVE=0 미설정: {out!r}")

    def test_10_gpu_no_conflict_under_load(self):
        """ACT 프록시가 GPU 상주한 상태에서 Ollama 20회 호출 — fallback 0.

        운영 가이드 §3: `gpu_arbiter.set_act_runtime(act_proxy)` 가 서버 기동 시
        주입돼 있어야 한다. 주입돼 있으면 reason() 호출 시 arbiter가 자동으로
        ACT pause/empty_cache → Ollama 호출 → resume 순으로 진행한다.
        """
        self.act.resume()
        self.assertTrue(self.act.is_running())

        fallbacks = 0
        for _ in range(20):
            r = self.reasoner.reason(
                "컵 치워줘", context={"known_objects": [{"id": "obj_001"}]}
            )
            if r.get("action") == "speak_only" and r.get("tts_text", "").startswith("잠시"):
                fallbacks += 1
            self.assertTrue(self.act.is_running(), "arbiter가 ACT resume 실패")
        self.assertEqual(fallbacks, 0, f"fallback {fallbacks}/20 — GPU 경합 의심")

    def test_20_transition_under_3s_p99(self):
        """acquire+release 전이 100회의 P99 < 3000ms."""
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
            r = httpx.get("http://127.0.0.1:9000/gpu/status", timeout=2.0).json()
            return r["ram_mb"] or 0

        time.sleep(10)
        baseline = ram_mb()
        self.assertGreater(baseline, 0, "tegrastats 샘플 없음 — sudo 권한 확인")
        for _ in range(100):
            self.reasoner.reason("테스트", context={"known_objects": []})
        time.sleep(10)
        final = ram_mb()
        delta = final - baseline
        print(f"[136] leak check: baseline={baseline}MB final={final}MB Δ={delta}MB")
        self.assertLess(delta, 150, f"RAM 누수 의심: Δ={delta}MB")


if __name__ == "__main__":
    unittest.main()
