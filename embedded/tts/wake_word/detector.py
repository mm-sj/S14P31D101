"""openWakeWord 기반 wake word detector.

프로젝트 내 다른 모듈에서 재사용 가능한 WakeWordDetector 클래스 제공.

사용 예:
    from tts.wake_word.detector import WakeWordDetector

    def on_wake(score):
        print(f"자비스 감지! (score={score:.3f})")

    detector = WakeWordDetector(threshold=0.3)
    detector.stream(callback=on_wake)
"""
import threading
import time
from collections import deque
from pathlib import Path
from typing import Callable, Optional

import numpy as np
import sounddevice as sd

# 이 모듈 기준으로 models 경로 고정 (프로젝트 루트의 tts/models/openwakeword/)
_THIS_DIR = Path(__file__).parent.resolve()
_MODELS_DIR = _THIS_DIR.parent / "models" / "openwakeword"


class WakeWordDetector:
    """openWakeWord ONNX 모델 기반 실시간 wake word 감지.

    특징:
        - 16kHz mono int16 오디오 스트리밍
        - threshold + cooldown 기반 트리거
        - 콜백 방식 비동기 감지
    """

    SAMPLE_RATE = 16000
    CHUNK_SAMPLES = 1280  # 80ms @ 16kHz (openWakeWord 표준 단위)

    def __init__(
        self,
        wakeword_model: Optional[Path] = None,
        melspec_model: Optional[Path] = None,
        embedding_model: Optional[Path] = None,
        threshold: float = 0.3,
        cooldown: float = 1.5,
    ):
        """
        Args:
            wakeword_model: 커스텀 wake word ONNX (기본: jarvis_ko.onnx)
            melspec_model:  멜스펙트로그램 전처리 ONNX
            embedding_model: 96차원 임베딩 ONNX
            threshold: 감지 임계값 (0.0~1.0). 0.3 권장
            cooldown: 연속 트리거 억제 시간(초)
        """
        self.wakeword_model = Path(wakeword_model) if wakeword_model else _MODELS_DIR / "jarvis_ko.onnx"
        self.melspec_model = Path(melspec_model) if melspec_model else _MODELS_DIR / "melspectrogram.onnx"
        self.embedding_model = Path(embedding_model) if embedding_model else _MODELS_DIR / "embedding_model.onnx"
        self.threshold = threshold
        self.cooldown = cooldown

        for f in (self.wakeword_model, self.melspec_model, self.embedding_model):
            if not f.exists():
                raise FileNotFoundError(f"모델 파일 없음: {f}")

        from openwakeword import Model
        self._model = Model(
            wakeword_models=[str(self.wakeword_model)],
            inference_framework="onnx",
            melspec_model_path=str(self.melspec_model),
            embedding_model_path=str(self.embedding_model),
        )

    def predict(self, audio_int16: np.ndarray) -> float:
        """단일 청크(int16, 길이 무관)를 추론. wake word score(0.0~1.0) 반환."""
        scores = self._model.predict(audio_int16)
        return float(list(scores.values())[0])

    def stream(
        self,
        callback: Callable[[float], None],
        device: Optional[int] = None,
        stop_event: Optional[threading.Event] = None,
    ) -> None:
        """Jabra 등 입력 장치에서 실시간 감지.

        Args:
            callback: wake word 감지 시 호출됨. 인자는 score(float).
            device: sounddevice 입력 장치 인덱스. None이면 Jabra 자동 감지 시도.
            stop_event: 외부에서 종료 신호를 보낼 Event. 없으면 Ctrl+C로만 종료.
        """
        if device is None:
            device = _find_jabra_device()

        queue: deque = deque(maxlen=50)
        lock = threading.Lock()
        last_trigger = 0.0

        def audio_cb(indata, frames, time_info, status):
            if status:
                pass  # under/overrun은 무시 (복구 가능)
            with lock:
                queue.append(indata[:, 0].copy())

        with sd.InputStream(
            device=device,
            channels=1,
            dtype="int16",
            samplerate=self.SAMPLE_RATE,
            blocksize=self.CHUNK_SAMPLES,
            callback=audio_cb,
        ):
            while True:
                if stop_event is not None and stop_event.is_set():
                    break

                with lock:
                    chunk = queue.popleft() if queue else None
                if chunk is None:
                    time.sleep(0.005)
                    continue

                score = self.predict(chunk)
                now = time.time()
                if score >= self.threshold and (now - last_trigger) > self.cooldown:
                    last_trigger = now
                    callback(score)


def _find_jabra_device() -> int:
    """입력 장치 중 Jabra 우선 선택. 16kHz 네이티브 지원 장치 우선."""
    devices = sd.query_devices()
    jabras = [i for i, d in enumerate(devices)
              if "jabra" in d["name"].lower() and d["max_input_channels"] > 0]
    if not jabras:
        return sd.default.device[0]
    for i in jabras:
        if int(devices[i]["default_samplerate"]) == 16000:
            return i
    return jabras[0]
