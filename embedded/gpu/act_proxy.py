"""ActGpuProxy — 실 ACT 정책 없이 GPU 점유/해제 의미만 재현하는 프록시.

목적:
- 완료조건 "GPU 충돌 없음"을 실측하기 위해 **실제 torch 텐서가 CUDA에 상주**해야 함.
- ACT 크기(600MB 대략치, lerobot ACT-small 기준)의 더미 파라미터를 GPU에 올리고
  30Hz 추론 루프를 흉내내어, pause/resume + empty_cache 동작을 실제로 검증한다.

주의: torch가 없는 환경에서도 import만은 성공해야 한다 (1호기는 torch 미설치 가능).
      실제 사용은 2호기 test_acceptance에서만.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Optional

logger = logging.getLogger("gpu.act_proxy")


class ActGpuProxy:
    def __init__(self, ckpt_size_mb: int = 600, infer_hz: float = 30.0) -> None:
        self._size_mb = ckpt_size_mb
        self._period_s = 1.0 / infer_hz
        self._model = None  # torch.nn.Module-like 대체
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._stop_evt = threading.Event()

    def _load(self) -> None:
        import torch  # 지연 import

        # size_mb를 float32 텐서로 채움: 1 float32 = 4B → N = size_mb * 1024 * 1024 / 4
        n = self._size_mb * 1024 * 1024 // 4
        self._model = torch.empty(n, dtype=torch.float32, device="cuda")
        logger.info("ACT proxy 로드: %d MB on cuda", self._size_mb)

    def _unload(self) -> None:
        import torch

        self._model = None
        torch.cuda.empty_cache()
        logger.info("ACT proxy 언로드 + empty_cache")

    def _loop(self) -> None:
        import torch

        while not self._stop_evt.is_set():
            # 30Hz 추론 흉내: 작은 matmul로 GR3D 활동 유발
            if self._model is not None:
                _ = torch.sum(self._model[:1024]).item()
            time.sleep(self._period_s)

    def resume(self) -> None:
        if self._running:
            return
        self._load()
        self._stop_evt.clear()
        self._thread = threading.Thread(target=self._loop, name="act-proxy", daemon=True)
        self._thread.start()
        self._running = True

    def pause(self) -> None:
        if not self._running:
            return
        self._stop_evt.set()
        if self._thread:
            self._thread.join(timeout=2.0)
        self._unload()
        self._running = False

    def is_running(self) -> bool:
        return self._running
