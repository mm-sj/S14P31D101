"""Layer 1(웨이크워드) → Layer 2(STT) 통합 오케스트레이션.

마이크를 단일 지점에서 오픈하고, 같은 오디오 청크를
  - openWakeWord detector (int16 변환)
  - sherpa-onnx STT (float32 원본)
양쪽으로 fan-out한다.

"자비스" 감지 시 STT 세션을 열고, endpoint/timeout 도달 시
사용자 콜백(on_text)으로 최종 텍스트를 전달한다.

사용 예:
    from voice.detector import MultiWakeWordDetector
    from voice.stt import StreamingSTT
    from voice.voice_pipeline import VoicePipeline

    detector = MultiWakeWordDetector(
        keyword_models={"jarvis": "hey_jarvis"},
        thresholds={"jarvis": 0.5},
        cooldowns={"jarvis": 1.5},
    )
    stt = StreamingSTT()

    pipeline = VoicePipeline(detector, stt, on_text=lambda t: print("STT:", t))
    pipeline.run()  # Ctrl+C로 종료
"""
from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable, Mapping
from typing import Optional

import numpy as np
import sounddevice as sd
from pathlib import Path

from voice.detector import MultiWakeWordDetector, _find_jabra_device
from voice.state import VoiceState, VoiceStateMachine

SAMPLE_RATE = 16000
CHUNK_SAMPLES = 1280  # 80ms @ 16kHz (openWakeWord 요구 청크 크기)
WAKE_KEYWORD = "jarvis"

KeywordHandler = Callable[[str, float], None]


class STTBackend:
    """Layer 2 STT 백엔드 덕 타이핑 계약.

    `voice.stt.StreamingSTT`(sherpa-onnx)와 `voice.stt_whisper.WhisperSTT`
    둘 다 이 계약을 만족하므로 VoicePipeline에 드롭인 교체 가능.
    Protocol로 강제하지는 않음(runtime isinstance 불필요).

    필수 멤버:
      - is_active: bool
      - start_session(on_text, on_partial=None) -> None
      - feed(audio_f32: np.ndarray) -> None
      - stop_session() -> None
    """


class VoicePipeline:
    """마이크 캡처 → detector + STT fan-out 오케스트레이터."""

    def __init__(
        self,
        detector: MultiWakeWordDetector,
        stt,  # STTBackend 덕 타이핑 (StreamingSTT | WhisperSTT)
        on_text: Callable[[str], None],
        on_partial: Optional[Callable[[str], None]] = None,
        extra_handlers: Optional[Mapping[str, KeywordHandler]] = None,
        wake_keyword: str = WAKE_KEYWORD,
        warmup_sec: float = 1.5,
        device: Optional[int] = None,
        state_machine: Optional[VoiceStateMachine] = None,
    ):
        """
        Args:
            detector: 145에서 구성한 MultiWakeWordDetector 인스턴스.
            stt: STTBackend 계약 만족 객체. StreamingSTT(sherpa) 또는 WhisperSTT 등.
            on_text: STT 최종 텍스트 콜백. endpoint/timeout/강제종료 시 호출.
            on_partial: (선택) STT 중간 결과 콜백.
            extra_handlers: wake 외 키워드(stop/cancel/yes/confirm) 처리용 dict.
                {keyword: fn(keyword, score)} 형태. 이 티켓 범위는 아니나 훅 제공.
            wake_keyword: STT 세션을 여는 트리거 키워드 (기본 "jarvis").
            warmup_sec: 스트림 시작 후 트리거 무시 기간 (detector FP 방지).
            device: sounddevice 입력 장치 인덱스. None이면 Jabra 우선 자동 탐색.
        """
        self._detector = detector
        self._stt = stt
        self._on_text = on_text
        self._on_partial = on_partial
        self._extra_handlers = dict(extra_handlers or {})
        self._wake_keyword = wake_keyword
        self._warmup_sec = warmup_sec
        self._device = device if device is not None else _find_jabra_device()

        self._stop_event = threading.Event()
        self._audio_queue: deque = deque(maxlen=50)
        self._queue_lock = threading.Lock()
        self._state_machine = state_machine

    def stop(self) -> None:
        """run() 루프를 종료시킨다. 진행 중인 STT 세션도 flush."""
        self._stop_event.set()

    def run(self) -> None:
        """마이크 스트림을 열고 감지/STT 루프를 돌린다. 블로킹."""

        def audio_cb(indata, frames, time_info, status):
            if status:
                pass  # under/overrun은 복구 가능, 무시
            with self._queue_lock:
                self._audio_queue.append(indata[:, 0].copy())

        with sd.InputStream(
            device=self._device,
            channels=1,
            dtype="float32",
            samplerate=SAMPLE_RATE,
            blocksize=CHUNK_SAMPLES,
            callback=audio_cb,
        ):
            stream_start = time.time()
            while not self._stop_event.is_set():
                with self._queue_lock:
                    chunk_f32 = self._audio_queue.popleft() if self._audio_queue else None
                if chunk_f32 is None:
                    time.sleep(0.005)
                    continue

                in_warmup = (time.time() - stream_start) < self._warmup_sec

                # int16 변환 (detector 용)
                chunk_i16 = self._float32_to_int16(chunk_f32)

                if in_warmup:
                    # warmup: context window 채우되 트리거는 무시
                    self._detector.predict(chunk_i16)
                    continue

                triggers = self._detector.check_triggers(chunk_i16)

                # S14P31D101-312: 같은 청크에 stop이 트리거되면 wake/기타 키워드 억제.
                # E-Stop 안전 우선 + 312 측정에서 발견된 stop→jarvis cross-trigger(2/10) 차단.
                # router.py KeywordRouter._should_suppress와 동일한 의도 — KeywordRouter
                # 운영 통합은 별도 티켓, 통합 시점에 본 inline 차단 제거.
                if any(kw == "stop" for kw, _ in triggers):
                    triggers = [(kw, sc) for kw, sc in triggers if kw == "stop"]

                wake_this_chunk = False
                for keyword, score in triggers:
                    if keyword == self._wake_keyword:
                        wake_this_chunk = True
                        self._handle_wake(score)
                    else:
                        handler = self._extra_handlers.get(keyword)
                        if handler is not None:
                            try:
                                handler(keyword, score)
                            except Exception as e:
                                # 핸들러 예외가 메인 루프를 죽이지 않도록
                                print(f"[voice_pipeline] handler 예외 {keyword}: {e}")

                # STT 세션 active이면 오디오 공급.
                # 단, 웨이크 감지된 청크는 "자비스" 꼬리가 섞이므로 건너뛴다.
                if self._stt.is_active and not wake_this_chunk:
                    # RESPONDING 상태(TTS 출력 중)면 echo 차단을 위해 STT feed 건너뜀
                    if (
                        self._state_machine is not None
                        and self._state_machine.current == VoiceState.RESPONDING
                    ):
                        continue

                    if (
                        self._state_machine is not None
                        and self._state_machine.current == VoiceState.WAKE
                    ):
                        self._state_machine.transition(VoiceState.LISTENING)
                    self._stt.feed(chunk_f32)

            # stop 요청 수신 → 진행 중 세션 flush
            if self._stt.is_active:
                self._stt.stop_session()

            if (
                self._state_machine is not None
                and self._state_machine.current != VoiceState.IDLE
            ):
                self._state_machine.transition(VoiceState.IDLE)

    def _handle_wake(self, score: float) -> None:
        """웨이크워드 감지 시 STT 세션 오픈."""
        if self._state_machine is not None:
            self._state_machine.transition(VoiceState.WAKE)

        try:
            from system_heartbeat import post_event
            post_event(f"🎙 자비스 감지 (score={score:.2f}) — 듣는 중")
        except Exception:
            pass

        threading.Thread(target=self._play_wake_sound, daemon=True).start()

        self._stt.start_session(
            on_text=self._wrap_on_text(),
            on_partial=self._on_partial,
        )

    def _play_wake_sound(self) -> None:
        _WAKE_SOUND = Path(__file__).parent / "assets" / "wake_sound.mp3"
        try:
            from tts.engine.player import _mp3_to_pcm, DEVICE
            samples, sr = _mp3_to_pcm(_WAKE_SOUND)
            import sounddevice as _sd
            _sd.play(samples * 0.5, samplerate=sr, device=DEVICE)
            _sd.wait()
        except Exception as e:
            print(f"[voice_pipeline] wake sound 재생 실패: {e}")

    def _wrap_on_text(self) -> Callable[[str], None]:
        """on_text 콜백을 감싸서 STT 종료 시 IDLE 전이를 자동 발행."""
        def wrapped(text: str) -> None:
            try:
                self._on_text(text)
            finally:
                try:
                    from system_heartbeat import post_event
                    post_event("✓ STT 세션 종료")
                except Exception:
                    pass
                if self._state_machine is not None:
                    self._state_machine.transition(VoiceState.IDLE)
        return wrapped

    @staticmethod
    def _float32_to_int16(audio_f32: np.ndarray) -> np.ndarray:
        """openWakeWord는 int16 PCM을 기대한다."""
        clipped = np.clip(audio_f32, -1.0, 1.0)
        return (clipped * 32767.0).astype(np.int16)
