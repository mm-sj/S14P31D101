"""sherpa-onnx Zipformer-Korean 기반 스트리밍 STT (Layer 2).

오디오 입력은 호출자가 주입한다 (마이크를 소유하지 않음 — fan-out 대비).
웨이크워드 감지 후 start_session()으로 세션 열고, feed()로 청크 공급,
endpoint 감지 또는 timeout 도달 시 on_text 콜백이 호출된다.

사용 예:
    from voice.stt import StreamingSTT

    stt = StreamingSTT()
    stt.start_session(on_text=lambda text: print("최종:", text))
    stt.feed(float32_chunk)  # 16kHz mono, 반복 호출
    # ... endpoint 또는 timeout 도달 시 내부에서 세션 종료 + 콜백
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Optional

import numpy as np

_THIS_DIR = Path(__file__).parent.resolve()
DEFAULT_MODEL_DIR = _THIS_DIR.parent / "models" / "sherpa-onnx-streaming-zipformer-korean-2024-06-16"

SAMPLE_RATE = 16000

# AGC (test_asr_mic.py와 동일)
NOISE_GATE_RMS = 0.005
AGC_TARGET_RMS = 0.15
AGC_MAX_GAIN = 10.0
AGC_ATTACK = 0.1
AGC_RELEASE = 0.01
AGC_INIT_GAIN = 3.0


class StreamingSTT:
    """sherpa-onnx OnlineRecognizer 래퍼 + 세션 수명 관리.

    세션 외부에서 feed()를 호출해도 무시된다 (웨이크 전 유휴 상태).
    endpoint 감지 또는 timeout_sec 도달 시 on_text 콜백 실행 후 자동 종료.
    """

    def __init__(
        self,
        model_dir: Optional[Path] = None,
        timeout_sec: float = 8.0,
        rule1_min_trailing_silence: float = 1.2,
        rule2_min_trailing_silence: float = 0.8,
        rule3_min_utterance_length: float = 5.0,
        num_threads: int = 2,
        use_int8: bool = True,
        hotwords_file: Optional[Path] = None,
        hotwords_score: float = 1.5,
    ):
        """
        Args:
            model_dir: Zipformer-Korean 모델 디렉토리.
            timeout_sec: 세션 최대 길이. endpoint 감지 없이 이 시간 지나면 강제 마무리.
            rule1/rule2/rule3: sherpa-onnx endpoint detection 파라미터.
            num_threads: ONNX 인퍼런스 스레드 수 (Jetson 기준 2 권장).
            use_int8: int8 양자화 모델 사용 여부 (encoder/joiner만 int8, decoder는 fp32).
            hotwords_file: (선택) 도메인 어휘 편향 파일. 한 줄에 하나씩 raw text.
                sherpa-onnx가 bpe.model로 내부 토크나이즈. 짧은 명령어 인식률 개선용.
            hotwords_score: hotwords 편향 강도 (1.0~3.0 권장). 너무 높으면 자연발화 왜곡.
        """
        import sherpa_onnx  # 임포트 지연 (테스트/문서 생성 시 무거운 의존성 회피)

        self._model_dir = Path(model_dir) if model_dir else DEFAULT_MODEL_DIR
        if not self._model_dir.exists():
            raise FileNotFoundError(f"STT 모델 디렉토리 없음: {self._model_dir}")

        suffix = ".int8.onnx" if use_int8 else ".onnx"
        enc = self._model_dir / f"encoder-epoch-99-avg-1{suffix}"
        dec = self._model_dir / "decoder-epoch-99-avg-1.onnx"  # decoder는 non-int8 권장
        joi = self._model_dir / f"joiner-epoch-99-avg-1{suffix}"
        tok = self._model_dir / "tokens.txt"
        for f in (enc, dec, joi, tok):
            if not f.exists():
                raise FileNotFoundError(f"STT 모델 파일 없음: {f}")

        bpe_vocab = self._model_dir / "bpe.model"
        extra_kwargs: dict = {}
        if hotwords_file is not None:
            hw_path = Path(hotwords_file)
            if not hw_path.exists():
                raise FileNotFoundError(f"hotwords 파일 없음: {hw_path}")
            if not bpe_vocab.exists():
                raise FileNotFoundError(f"bpe.model 없음 (hotwords용): {bpe_vocab}")
            # modeling_unit="cjkchar": 각 한글 음절을 단일 토큰으로 매칭.
            # bpe 모드는 bpe.vocab 파일(token↔score)이 필요한데 모델 배포본에 없음.
            # cjkchar는 tokens.txt에 단일 한글 토큰이 2270/5000개 존재해 biasing 가능.
            # hotwords 파일은 "컵 치 워 줘"처럼 각 글자 space-separated 형식이어야 함.
            extra_kwargs.update(
                hotwords_file=str(hw_path),
                hotwords_score=hotwords_score,
                modeling_unit="cjkchar",
                # hotwords는 modified_beam_search에서만 동작 (sherpa-onnx 제약)
                decoding_method="modified_beam_search",
            )

        self._recognizer = sherpa_onnx.OnlineRecognizer.from_transducer(
            encoder=str(enc),
            decoder=str(dec),
            joiner=str(joi),
            tokens=str(tok),
            num_threads=num_threads,
            sample_rate=SAMPLE_RATE,
            feature_dim=80,
            provider="cpu",
            enable_endpoint_detection=True,
            rule1_min_trailing_silence=rule1_min_trailing_silence,
            rule2_min_trailing_silence=rule2_min_trailing_silence,
            rule3_min_utterance_length=rule3_min_utterance_length,
            **extra_kwargs,
        )

        self._timeout_sec = timeout_sec

        self._lock = threading.Lock()
        self._stream = None
        self._active = False
        self._session_start = 0.0
        self._on_text: Optional[Callable[[str], None]] = None
        self._on_partial: Optional[Callable[[str], None]] = None
        self._last_partial = ""
        self._agc_gain = AGC_INIT_GAIN

    @property
    def is_active(self) -> bool:
        return self._active

    def start_session(
        self,
        on_text: Callable[[str], None],
        on_partial: Optional[Callable[[str], None]] = None,
    ) -> None:
        """STT 세션을 연다. 이미 열린 세션이 있으면 먼저 종료(flush)한다.

        Args:
            on_text: endpoint/timeout/강제종료 시 최종 텍스트로 호출되는 콜백.
                빈 문자열이어도 호출된다 (사용자가 발화 없음으로 판단할 수 있게).
            on_partial: (선택) 인식 중간 결과 콜백. 같은 텍스트가 연속 호출되지 않도록 중복 제거됨.
        """
        with self._lock:
            if self._active:
                self._finalize_locked(reason="restart")
            self._stream = self._recognizer.create_stream()
            self._active = True
            self._session_start = time.monotonic()
            self._on_text = on_text
            self._on_partial = on_partial
            self._last_partial = ""
            self._agc_gain = AGC_INIT_GAIN

    def feed(self, audio_f32: np.ndarray) -> None:
        """오디오 청크(float32, 16kHz mono)를 공급한다.

        세션이 열려 있지 않으면 no-op.
        endpoint 감지 또는 timeout 도달 시 내부에서 세션을 종료하고 on_text 콜백을 실행한다.
        """
        if not self._active:
            return

        samples = self._agc(audio_f32)

        with self._lock:
            if not self._active or self._stream is None:
                return
            self._stream.accept_waveform(SAMPLE_RATE, samples)
            while self._recognizer.is_ready(self._stream):
                self._recognizer.decode_stream(self._stream)

            if self._on_partial is not None:
                partial = self._recognizer.get_result(self._stream).strip()
                if partial and partial != self._last_partial:
                    self._last_partial = partial
                    # 콜백 실행은 lock 밖에서 (deadlock 방지)
                    on_partial = self._on_partial
                    threading.Thread(
                        target=on_partial, args=(partial,), daemon=True
                    ).start()

            if self._recognizer.is_endpoint(self._stream):
                self._finalize_locked(reason="endpoint")
                return

            if time.monotonic() - self._session_start > self._timeout_sec:
                self._finalize_locked(reason="timeout")

    def stop_session(self) -> None:
        """세션을 강제 종료한다. 현재까지 디코딩된 텍스트를 on_text로 flush."""
        with self._lock:
            if self._active:
                self._finalize_locked(reason="stop")

    def _finalize_locked(self, reason: str) -> None:
        """lock 소유 상태에서 호출. 텍스트 flush + 세션 종료."""
        text = ""
        if self._stream is not None:
            text = self._recognizer.get_result(self._stream).strip()
        on_text = self._on_text

        self._active = False
        self._stream = None
        self._on_text = None
        self._on_partial = None
        self._last_partial = ""

        if on_text is not None:
            # lock 밖에서 실행 (콜백 안에서 다시 start_session 호출해도 안전)
            threading.Thread(target=on_text, args=(text,), daemon=True).start()

    def _agc(self, audio_f32: np.ndarray) -> np.ndarray:
        """노이즈 게이트 + AGC. test_asr_mic.py와 동일 파라미터."""
        if audio_f32.ndim > 1:
            audio_f32 = audio_f32[:, 0]
        raw = audio_f32.astype(np.float32, copy=False)
        rms = float(np.sqrt(np.mean(raw ** 2)))

        if rms < NOISE_GATE_RMS:
            return np.zeros_like(raw)

        if rms > 1e-6:
            target_gain = min(AGC_TARGET_RMS / rms, AGC_MAX_GAIN)
        else:
            target_gain = self._agc_gain
        if target_gain > self._agc_gain:
            self._agc_gain += (target_gain - self._agc_gain) * AGC_ATTACK
        else:
            self._agc_gain += (target_gain - self._agc_gain) * AGC_RELEASE

        return np.clip(raw * self._agc_gain, -1.0, 1.0).astype(np.float32)
