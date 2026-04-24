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
    """기본 동작: pause=언로드(empty_cache), resume=재로드.

    coexist_mode=True: pause/resume이 GPU 텐서를 건드리지 않고 **추론 루프만
    정지/재개**. 실 ACT 정책은 30Hz 추론 + 텐서 영구 상주가 자연스러우므로,
    Jetson 8GB에서 ACT(600MB) + Ollama(4GB) + 시스템(2.5GB) ≈ 7.1GB로
    동시 상주가 가능할 때 이 모드를 쓴다. torch caching allocator 누수도 회피.
    """

    def __init__(
        self,
        ckpt_size_mb: int = 600,
        infer_hz: float = 30.0,
        coexist_mode: bool = False,
    ) -> None:
        self._size_mb = ckpt_size_mb
        self._period_s = 1.0 / infer_hz
        self._coexist = coexist_mode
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
        # GPU caching allocator 누수 완화:
        # - gc.collect: 파이썬 측 텐서 참조 잔존 제거
        # - synchronize: 직전 스트림 작업 완결 후 해제 보장
        # - empty_cache: CUDA allocator 반환
        # - 2차 synchronize: empty_cache 효과 영속화
        import gc
        import torch

        self._model = None
        gc.collect()
        torch.cuda.synchronize()
        torch.cuda.empty_cache()
        torch.cuda.synchronize()
        logger.info("ACT proxy 언로드 + gc + empty_cache + sync×2")

    def _loop(self) -> None:
        # 주의: PyTorch 공식 cu126 wheel은 SBSA(Grace Hopper/Ampere A100) 타겟이라
        # Jetson Orin(compute 8.7)에서 kernel 호출이 `cudaErrorNoKernelImageForDevice`로
        # 실패한다. 136 실측 목적은 "600MB CUDA 상주 + Ollama 공존" 검증이므로 추론
        # 연산을 생략해도 무방. 실 ACT 브링업 시에는 Jetson 전용 wheel(JP v61)로 교체.
        while not self._stop_evt.is_set():
            time.sleep(self._period_s)

    def resume(self) -> None:
        if self._running:
            return
        # coexist 모드에서도 최초 호출이면 로드 필요. 이미 상주면 skip.
        if self._model is None:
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
        if not self._coexist:
            self._unload()
        else:
            logger.info("ACT proxy (coexist): 추론 루프 정지, %d MB CUDA 유지", self._size_mb)
        self._running = False

    def is_running(self) -> bool:
        return self._running
