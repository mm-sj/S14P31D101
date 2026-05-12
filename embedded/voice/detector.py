"""openWakeWord 기반 멀티 키워드 감지기.

내장 모델(hey_jarvis 등, tflite)과 커스텀 ONNX 모델(stop_ko 등)을 혼합 사용하여
키워드별 threshold/cooldown으로 트리거 이벤트를 방출한다.

사용 예:
    from voice.detector import MultiWakeWordDetector

    detector = MultiWakeWordDetector(
        keyword_models={"jarvis": "hey_jarvis", "stop": "stop_ko.onnx"},
        thresholds={"jarvis": 0.5, "stop": 0.85},
        cooldowns={"jarvis": 1.5, "stop": 0.0},
    )
    detector.stream(callback=lambda kw, score: print(kw, score))
"""
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Optional

import numpy as np
import sounddevice as sd

_THIS_DIR = Path(__file__).parent.resolve()
DEFAULT_MODELS_DIR = _THIS_DIR / "models" / "openwakeword"
DEFAULT_MELSPEC = DEFAULT_MODELS_DIR / "melspectrogram.onnx"
DEFAULT_EMBEDDING = DEFAULT_MODELS_DIR / "embedding_model.onnx"


class MultiWakeWordDetector:
    """여러 openWakeWord ONNX 모델을 병렬 추론하는 실시간 감지기.

    키워드별로 threshold / cooldown을 개별 설정할 수 있다.
    안전 키워드(E-Stop)는 cooldown=0.0으로 주면 매 청크마다 트리거 가능.
    """

    SAMPLE_RATE = 16000
    CHUNK_SAMPLES = 1280  # 80ms @ 16kHz (openWakeWord 표준)

    def __init__(
        self,
        keyword_models: Mapping[str, str | Path],
        thresholds: Optional[Mapping[str, float]] = None,
        cooldowns: Optional[Mapping[str, float]] = None,
        default_threshold: float = 0.3,
        default_cooldown: float = 1.5,
        melspec_model: Optional[Path] = None,
        embedding_model: Optional[Path] = None,
        models_dir: Optional[Path] = None,
        inference_framework: str = "tflite",
    ):
        """
        Args:
            keyword_models: {"jarvis": "hey_jarvis", "stop": "stop_ko.onnx", ...}
                값이 .onnx 파일명이면 models_dir 기준으로 해석 (커스텀 모델).
                확장자 없는 이름(예: "hey_jarvis")은 openWakeWord 내장 모델로 취급.
            thresholds: 키워드별 감지 임계값(0~1). 누락 키는 default_threshold.
            cooldowns: 키워드별 연속 트리거 억제 시간(초). 누락 키는 default_cooldown.
            default_threshold, default_cooldown: 키별 설정 누락 시 기본값.
            melspec_model, embedding_model: 공용 전처리 ONNX 경로.
            models_dir: keyword_models 값이 파일명일 때 기준 디렉토리.
            inference_framework: openWakeWord 추론 프레임워크 ("tflite" 또는 "onnx").
                내장 모델(hey_jarvis 등)은 tflite 권장. 커스텀 ONNX 모델은 자동으로 onnx로 로드.
        """
        self._base_dir = Path(models_dir) if models_dir else DEFAULT_MODELS_DIR

        # openwakeword predict 결과 key ↔ user-facing 키워드 이름 매핑.
        # 내장 모델: 모델 이름이 key (예: "hey_jarvis")
        # 커스텀 모델: ONNX 파일 stem이 key (예: "stop_ko")
        self._keyword_to_model: dict[str, str] = {}  # keyword -> model name or file path
        self._stem_to_keyword: dict[str, str] = {}
        self._builtin_keywords: set[str] = set()

        for keyword, path_or_name in keyword_models.items():
            name_str = str(path_or_name)
            # 확장자가 없으면 내장 모델로 취급
            if "." not in Path(name_str).name:
                self._keyword_to_model[keyword] = name_str
                self._stem_to_keyword[name_str] = keyword
                self._builtin_keywords.add(keyword)
            else:
                p = Path(name_str)
                if not p.is_absolute() and not p.exists():
                    p = self._base_dir / p
                if not p.exists():
                    raise FileNotFoundError(f"모델 파일 없음: {p} (키워드={keyword})")
                self._keyword_to_model[keyword] = str(p)
                self._stem_to_keyword[p.stem] = keyword

        self._thresholds: dict[str, float] = {
            k: (thresholds or {}).get(k, default_threshold) for k in self._keyword_to_model
        }
        self._cooldowns: dict[str, float] = {
            k: (cooldowns or {}).get(k, default_cooldown) for k in self._keyword_to_model
        }

        # tflite framework 사용 시 preprocessor 경로 안 넘김 → openwakeword가 bundled
        # tflite 전처리(melspec/embedding)를 자동 로드. ONNX 경로 강제하면 framework
        # 충돌("tflite framework selected but onnx models were provided")로 init 실패.
        # 호출자가 명시적으로 melspec/embedding 경로를 지정한 경우는 그대로 사용.
        from openwakeword import Model
        model_kwargs: dict = {
            "wakeword_models": list(self._keyword_to_model.values()),
            "inference_framework": inference_framework,
        }
        if inference_framework == "onnx" or melspec_model is not None or embedding_model is not None:
            self._melspec = Path(melspec_model) if melspec_model else DEFAULT_MELSPEC
            self._embedding = Path(embedding_model) if embedding_model else DEFAULT_EMBEDDING
            for f in (self._melspec, self._embedding):
                if not f.exists():
                    raise FileNotFoundError(f"공용 전처리 모델 없음: {f}")
            model_kwargs["melspec_model_path"] = str(self._melspec)
            model_kwargs["embedding_model_path"] = str(self._embedding)
        else:
            # tflite + 기본 경로 → bundled tflite preprocessor 사용
            self._melspec = None
            self._embedding = None
        self._model = Model(**model_kwargs)

        self._last_trigger: dict[str, float] = {k: 0.0 for k in self._keyword_to_model}

    @property
    def keywords(self) -> tuple[str, ...]:
        return tuple(self._keyword_to_model)

    def predict(self, audio_int16: np.ndarray) -> dict[str, float]:
        """단일 청크 추론. 키워드별 score dict 반환 (cooldown 미적용)."""
        raw_scores = self._model.predict(audio_int16)
        return {
            self._stem_to_keyword[stem]: float(score)
            for stem, score in raw_scores.items()
            if stem in self._stem_to_keyword
        }

    def check_triggers(self, audio_int16: np.ndarray) -> list[tuple[str, float]]:
        """threshold + cooldown을 통과한 (keyword, score) 리스트 반환.

        같은 청크에서 여러 키워드가 동시 트리거될 수 있다 — 호출자(Router)가 우선순위 정렬.
        """
        scores = self.predict(audio_int16)
        now = time.time()
        triggered: list[tuple[str, float]] = []
        for keyword, score in scores.items():
            if score < self._thresholds[keyword]:
                continue
            if now - self._last_trigger[keyword] <= self._cooldowns[keyword]:
                continue
            self._last_trigger[keyword] = now
            triggered.append((keyword, score))
        return triggered

    def stream(
        self,
        callback: Optional[Callable[[str, float], None]] = None,
        batch_callback: Optional[Callable[[list[tuple[str, float]]], None]] = None,
        device: Optional[int] = None,
        stop_event: Optional[threading.Event] = None,
        warmup_sec: float = 1.5,
    ) -> None:
        """입력 장치에서 실시간 감지.

        콜백 방식(둘 중 하나 필수):
            - callback: 트리거마다 callback(keyword, score) 개별 호출
            - batch_callback: 같은 청크에서 나온 모든 트리거를 리스트로 한 번에 호출.
              동시 트리거 시 우선순위 정렬이 필요하면 batch_callback + KeywordRouter.dispatch_batch 사용.

        Args:
            warmup_sec: 스트림 시작 후 트리거 무시 기간(초).
                마이크 DC offset, ALSA 버퍼 초기화 등 transient noise로 인한 초기 FP 차단용.
                기본 1.5초. openWakeWord의 frame context(76 frames ≈ 1.52s)가 채워질 때까지 안정화.
        """
        if callback is None and batch_callback is None:
            raise ValueError("callback 또는 batch_callback 중 하나는 지정해야 합니다")
        if callback is not None and batch_callback is not None:
            raise ValueError("callback과 batch_callback을 동시에 지정할 수 없습니다")

        if device is None:
            device = _find_jabra_device()

        queue: deque = deque(maxlen=50)
        lock = threading.Lock()

        def audio_cb(indata, frames, time_info, status):
            if status:
                pass  # under/overrun은 복구 가능, 무시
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
            stream_start = time.time()
            while True:
                if stop_event is not None and stop_event.is_set():
                    break
                with lock:
                    chunk = queue.popleft() if queue else None
                if chunk is None:
                    time.sleep(0.005)
                    continue
                if time.time() - stream_start < warmup_sec:
                    # 청크는 모델에 먹여서 context window를 채우되, 트리거는 억제
                    self.predict(chunk)
                    # cooldown도 갱신하지 않도록 check_triggers 호출 없이 종료
                    continue
                triggers = self.check_triggers(chunk)
                if not triggers:
                    continue
                if batch_callback is not None:
                    batch_callback(triggers)
                else:
                    for keyword, score in triggers:
                        callback(keyword, score)


def _find_jabra_device() -> int:
    """Jabra 우선 선택. 16kHz 네이티브 지원 장치 우선."""
    devices = sd.query_devices()
    jabras = [i for i, d in enumerate(devices)
              if "jabra" in d["name"].lower() and d["max_input_channels"] > 0]
    if not jabras:
        return sd.default.device[0]
    for i in jabras:
        if int(devices[i]["default_samplerate"]) == 16000:
            return i
    return jabras[0]
