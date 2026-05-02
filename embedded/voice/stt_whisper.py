"""faster-whisper 기반 STT (Layer 2 대안 백엔드).

Whisper는 non-streaming 모델이라 전체 오디오 청크를 한 번에 디코딩한다.
StreamingSTT(sherpa-onnx)와 동일 인터페이스(start_session/feed/stop_session)로
드롭인 가능하도록 내부에서 VAD로 endpoint를 판정하고, 감지되면 누적 버퍼를
Whisper에 넘긴다.

사용 예:
    from voice.stt_whisper import WhisperSTT

    stt = WhisperSTT(model_size="small")
    stt.start_session(on_text=print)
    stt.feed(chunk_f32)  # 반복
    # ... endpoint 감지 시 자동 전사 + on_text 콜백
"""
from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Optional

import numpy as np

SAMPLE_RATE = 16000

# VAD: test_asr_mic.py / stt.py의 노이즈 게이트와 동일 임계값
VAD_RMS_THRESHOLD = 0.005

# S14P31D101-310: 도메인 어휘 default 파일. 환경변수 STT_HOTWORDS 미설정 시 자동 로드.
DEFAULT_HOTWORDS_FILE = Path(__file__).parent / "hotwords_310_whisper.txt"


def load_hotwords_from_env() -> Optional[str]:
    """`STT_HOTWORDS` 환경변수를 faster-whisper hotwords string으로 해석.

    - 미설정 → `hotwords_310_whisper.txt` 줄바꿈 공백 치환 string
    - 빈 문자열 "" → None (명시적 비활성화)
    - 명시 값 → 그대로 사용
    """
    val = os.environ.get("STT_HOTWORDS")
    if val is None:
        if DEFAULT_HOTWORDS_FILE.exists():
            return DEFAULT_HOTWORDS_FILE.read_text().replace("\n", " ").strip() or None
        return None
    if val == "":
        return None
    return val


class WhisperSTT:
    """faster-whisper 래퍼 + 세션/VAD 기반 endpoint 판정.

    sherpa-onnx와 달리 Whisper는 streaming이 아니므로 feed() 중에는 버퍼만 쌓고,
    VAD로 trailing silence를 추적해 endpoint 도달 시 한 번에 transcribe.
    """

    def __init__(
        self,
        model_size: str = "small",
        device: str = "cpu",
        compute_type: str = "int8",
        language: str = "ko",
        beam_size: int = 5,
        timeout_sec: float = 10.0,
        rule1_min_trailing_silence: float = 1.2,
        rule2_min_trailing_silence: float = 0.8,
        num_workers: int = 1,
        vad_filter_internal: bool = False,
        hotwords: Optional[str] = None,
    ):
        """
        Args:
            model_size: "tiny", "base", "small", "medium", "large-v3". Jetson CPU는 small이 현실적.
            device: "cpu" | "cuda". Jetson aarch64는 ctranslate2 CUDA wheel 부재 → cpu.
            compute_type: "int8" | "float32" | "float16". CPU는 int8 권장.
            language: Whisper 언어 코드. 한국어 = "ko".
            beam_size: 디코딩 beam. 1=greedy, 5=default beam search (정확도↑, 속도↓).
            timeout_sec: 세션 최대 길이. endpoint 없이 이 시간 지나면 강제 전사.
            rule1_min_trailing_silence: 발화 시작 전 허용 침묵 (사용자 반응 시간).
            rule2_min_trailing_silence: 발화 중 꼬리 침묵 → 종료.
            num_workers: ctranslate2 병렬 워커. Jetson는 1 권장.
            vad_filter_internal: Whisper 내장 VAD 필터 사용 여부. 내부 VAD가 이미
                endpoint를 잘라낸 뒤 transcribe하므로 False 권장.
        """
        from faster_whisper import WhisperModel  # 임포트 지연

        self._model = WhisperModel(
            model_size,
            device=device,
            compute_type=compute_type,
            num_workers=num_workers,
        )
        self._language = language
        self._beam_size = beam_size
        self._timeout_sec = timeout_sec
        self._rule1 = rule1_min_trailing_silence
        self._rule2 = rule2_min_trailing_silence
        self._vad_filter_internal = vad_filter_internal
        self._hotwords = hotwords

        self._lock = threading.Lock()
        self._active = False
        self._session_start = 0.0
        self._on_text: Optional[Callable[[str], None]] = None
        self._buffer_chunks: list[np.ndarray] = []
        self._trailing_silence_sec = 0.0
        self._has_speech = False

    @property
    def is_active(self) -> bool:
        return self._active

    def start_session(
        self,
        on_text: Callable[[str], None],
        on_partial: Optional[Callable[[str], None]] = None,  # 인터페이스 호환용. 미사용.
    ) -> None:
        """세션 시작. on_partial은 Whisper 특성상 지원 안 함 (non-streaming)."""
        with self._lock:
            if self._active:
                self._finalize_locked(reason="restart")
            self._active = True
            self._session_start = time.monotonic()
            self._on_text = on_text
            self._buffer_chunks = []
            self._trailing_silence_sec = 0.0
            self._has_speech = False

    def feed(self, audio_f32: np.ndarray) -> None:
        """float32 청크를 버퍼에 추가. VAD로 endpoint 판정."""
        if not self._active:
            return

        if audio_f32.ndim > 1:
            audio_f32 = audio_f32[:, 0]
        chunk = audio_f32.astype(np.float32, copy=False)
        chunk_dur = len(chunk) / SAMPLE_RATE

        with self._lock:
            if not self._active:
                return
            self._buffer_chunks.append(chunk)

            rms = float(np.sqrt(np.mean(chunk ** 2)))
            if rms >= VAD_RMS_THRESHOLD:
                self._has_speech = True
                self._trailing_silence_sec = 0.0
            else:
                self._trailing_silence_sec += chunk_dur

            # endpoint 판정
            silence_limit = self._rule2 if self._has_speech else self._rule1
            elapsed = time.monotonic() - self._session_start
            if self._trailing_silence_sec >= silence_limit:
                self._finalize_locked(reason="endpoint")
                return
            if elapsed > self._timeout_sec:
                self._finalize_locked(reason="timeout")

    def stop_session(self) -> None:
        with self._lock:
            if self._active:
                self._finalize_locked(reason="stop")

    def _finalize_locked(self, reason: str) -> None:
        """lock 소유 상태에서 호출. 버퍼 전사 후 on_text."""
        buffer = self._buffer_chunks
        has_speech = self._has_speech
        on_text = self._on_text

        self._active = False
        self._on_text = None
        self._buffer_chunks = []
        self._trailing_silence_sec = 0.0
        self._has_speech = False

        if on_text is None:
            return

        # 발화가 없었으면 바로 빈 문자열 emit
        if not has_speech or not buffer:
            threading.Thread(target=on_text, args=("",), daemon=True).start()
            return

        audio = np.concatenate(buffer).astype(np.float32, copy=False)

        # 전사는 오래 걸릴 수 있으므로 별도 스레드에서 수행
        def _transcribe_and_emit():
            try:
                segments, _info = self._model.transcribe(
                    audio,
                    language=self._language,
                    beam_size=self._beam_size,
                    vad_filter=self._vad_filter_internal,
                    hotwords=self._hotwords,
                )
                text = " ".join(seg.text.strip() for seg in segments).strip()
            except Exception as e:
                print(f"[WhisperSTT] 전사 실패: {e}")
                text = ""
            on_text(text)

        threading.Thread(target=_transcribe_and_emit, daemon=True).start()
