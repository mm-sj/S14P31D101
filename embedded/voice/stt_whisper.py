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

S14P31D101-314 (2026-05-04 결정) — 운영 default 변경:
    - model_size = "small" (147/146 정합, Phase 2A 기준 최우수 정확도)
    - beam_size  : 5 → 1 (greedy)
        Phase 2B 측정에서 beam=5는 일부 케이스 회귀 ("컵 치워줘"→"컵 치워 저거",
        "외출할 거니까 정리 부탁해"→"맥주를 할 거니까 정리 부탁해") 부작용 확정.
        edge_quiet 제외 평균 CER 16.4%로 동일하나 회귀 위험으로 beam=1 채택.
    - vad_filter_internal : False → True
        Whisper 내장 Silero VAD. 일반 발화에서 무음 구간 차단 안전 default.
    - S14P31D101-326 (2026-05-05) — edge_quiet 환각 차단 (옵션 C):
        transcribe 후처리에서 HALLUCINATION_PATTERNS 부분 매칭 + 구두점 strip.
        환각 변종(고고맙습니다, 고, 수고하셨습니다.)을 substring으로 흡수.
        ENV STT_HALLUCINATION_FILTER=0으로 비활성화 가능.
        319 LLM fallback과 영역 분리 (319 정확 일치 / 326 STT 단 부분 매칭).
    - device : 환경변수 STT_DEVICE 토글
        "cpu" (기본) — Phase 4 2차 합격선 (P95 warm 4.9s, mean CER edge_quiet
            제외 16.4%) 채택. Jetson aarch64 ctranslate2 PyPI wheel은 CUDA 미빌드.
        "cuda" — S14P31D101-321 (P0, ctranslate2 CUDA 빌드) 완료 시 1차 합격선
            진입 (P95 ≤ 2초 + CER ≤ 10%). 코드 변경 없이 환경변수만 변경.
"""
from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Optional

import numpy as np

from llm.reason import HALLUCINATION_PATTERNS

SAMPLE_RATE = 16000

# VAD: test_asr_mic.py / stt.py의 노이즈 게이트와 동일 임계값
VAD_RMS_THRESHOLD = 0.005

# S14P31D101-326: STT 출력 환각 PATTERNS 마스킹 토글. default=1 (활성).
STT_HALLUCINATION_FILTER = os.environ.get("STT_HALLUCINATION_FILTER", "1") != "0"


def _is_partial_hallucination(text: str) -> bool:
    """326 옵션 C: PATTERNS 부분 매칭 + 구두점/공백 strip.

    환각 변종(고고맙습니다, 고, 수고하셨습니다.)을 substring 으로 흡수.
    319는 LLM 단 정확 일치, 326은 STT 단 부분 매칭. 영역 분리.
    """
    if not text:
        return False
    stripped = text.strip(" ,.!?。")
    return any(p in stripped for p in HALLUCINATION_PATTERNS)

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
        device: Optional[str] = None,
        compute_type: str = "int8",
        language: str = "ko",
        beam_size: int = 1,
        timeout_sec: float = 10.0,
        rule1_min_trailing_silence: float = 1.2,
        rule2_min_trailing_silence: float = 0.8,
        num_workers: int = 1,
        vad_filter_internal: bool = True,
        hotwords: Optional[str] = None,
    ):
        """
        Args:
            model_size: "tiny", "base", "small", "medium", "large-v3". Jetson CPU는 small이 현실적.
            device: "cpu" | "cuda" | None. None 이면 환경변수 `STT_DEVICE` 또는 "cpu".
                S14P31D101-314 결정: 기본 cpu, 321 spike 완료 시 STT_DEVICE=cuda 토글.
            compute_type: "int8" | "float32" | "float16". CPU는 int8 권장.
            language: Whisper 언어 코드. 한국어 = "ko".
            beam_size: 디코딩 beam. 1=greedy (314 채택), 5=default beam search.
                314 Phase 2B 측정에서 beam=5는 일부 케이스 회귀 부작용 → 1 권장.
            timeout_sec: 세션 최대 길이. endpoint 없이 이 시간 지나면 강제 전사.
            rule1_min_trailing_silence: 발화 시작 전 허용 침묵 (사용자 반응 시간).
            rule2_min_trailing_silence: 발화 중 꼬리 침묵 → 종료.
            num_workers: ctranslate2 병렬 워커. Jetson는 1 권장.
            vad_filter_internal: Whisper 내장 Silero VAD 필터 사용 여부.
                314 결정: True (default). 일반 발화 무음 구간 차단 안전.
                단, 조용한 발화 환각 차단 효과는 부재 — 시연 운영 가이드 참조.
        """
        from faster_whisper import WhisperModel  # 임포트 지연

        # device: None 이면 STT_DEVICE 환경변수 → "cpu" 순서로 결정
        # device: None means resolve via STT_DEVICE env var, fallback "cpu"
        if device is None:
            device = os.environ.get("STT_DEVICE", "cpu")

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
            if STT_HALLUCINATION_FILTER and _is_partial_hallucination(text):
                print(f"[WhisperSTT][326] partial hallucination filtered: {text!r}")
                text = ""
            on_text(text)

        threading.Thread(target=_transcribe_and_emit, daemon=True).start()
