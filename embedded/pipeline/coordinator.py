"""DeskMate 1호기 메인 오케스트레이터.

146 VoicePipeline → 139 ModeRouter → 132 v3 reason → 137 edge-tts 배선.

파이프라인:
    마이크 → openWakeWord("자비스") → Whisper STT → on_text(text)
                                                       ↓
                       mode.ModeRouter.route(text)
                           ├── Tier 1 keyword path → ModeState.set() + 확인 TTS
                           └── Tier 2/3 LLM path   → Ollama reason + action 처리 TTS
                                                       ↓
                       WSPublisher → 2호기로 status.mode 전파
"""

from __future__ import annotations

import asyncio
import logging
import tempfile
from pathlib import Path
from typing import Optional

from llm.reason import OllamaReasoner
from mode.router import ModeRouter
from mode.state import MODE_STATE, ModeState
from network.ws_publisher import WSPublisher
from tts.engine.engine import synthesize_to_file
from tts.engine.player import play_file
from voice.detector import MultiWakeWordDetector
from voice.stt_whisper import WhisperSTT
from voice.voice_pipeline import VoicePipeline
from voice.state import VoiceState, VoiceStateMachine

logger = logging.getLogger("coordinator")


class Coordinator:
    """1호기 프로덕션 파이프라인 진입점."""

    def __init__(
        self,
        detector: MultiWakeWordDetector,
        stt: WhisperSTT,
        reasoner: OllamaReasoner,
        router: Optional[ModeRouter] = None,
        ws_publisher: Optional[WSPublisher] = None,
        mode_state: ModeState = MODE_STATE,
    ) -> None:
        self._detector = detector
        self._stt = stt
        self._reasoner = reasoner
        self._router = router or ModeRouter(reasoner=reasoner, mode_state=mode_state)
        self._ws_publisher = ws_publisher
        self._state = mode_state
        self._pipeline: Optional[VoicePipeline] = None
        self._voice_state = VoiceStateMachine()

    def _on_text(self, text: str) -> None:
        """STT 최종 텍스트 콜백. stt_whisper 워커 스레드에서 호출된다."""
        text = (text or "").strip()
        if not text:
            return
        logger.info(f"STT → {text!r}")

        if self._ws_publisher is not None:
            self._ws_publisher.send_stt_command(text)

        try:
            result = self._router.route(text)
        except Exception as e:
            logger.error(f"router.route 예외: {e}")
            return

        logger.info(
            f"route: path={result.path} tier={result.tier} "
            f"action={result.action} mode={result.mode} changed={result.mode_changed}"
        )

        if result.tts_text:
            self._speak(result.tts_text)

    def _on_estop(self, keyword: str, score: float) -> None:
        """openWakeWord "멈춰" 감지 핸들러. detector 콜백 스레드에서 호출.

        2호기로 e_stop 즉시 발행. 진행 중 STT 세션이 있으면 끊고 IDLE로 복귀시킨다.
        TTS 재생 중이라도 RESPONDING 상태는 _speak finally에서 정리되므로 건드리지 않는다.
        """
        logger.warning(f"E-Stop 감지: keyword={keyword!r} score={score:.3f}")

        if self._ws_publisher is not None:
            self._ws_publisher.send_estop(reason=f"Voice E-Stop ({keyword}, score={score:.2f})")

        if self._pipeline is not None and self._stt.is_active:
            try:
                self._stt.stop_session()
            except Exception as e:
                logger.error(f"E-Stop STT 종료 실패: {e}")

        if self._voice_state.current != VoiceState.IDLE:
            self._voice_state.transition(VoiceState.IDLE)

    def _speak(self, text: str) -> None:
        """동기 TTS: edge-tts로 합성 → Jabra로 재생. on_text 흐름 안에서 블로킹.

        Whisper 전사 4~5s + LLM reason 수 초 + 이 TTS 4~5s가 직렬이다. 다음 발화는
        VoicePipeline이 on_text 반환 후 다시 wake 감지를 받아야 들어온다.
        """
        self._voice_state.transition(VoiceState.RESPONDING)
        try:
            tmp = Path(tempfile.mktemp(suffix=".mp3"))
            asyncio.run(synthesize_to_file(text, tmp))
            play_file(tmp)
            tmp.unlink(missing_ok=True)
        except Exception as e:
            logger.error(f"TTS 실패: {e}")
        finally:
            self._voice_state.transition(VoiceState.IDLE)

    def run(self) -> None:
        """메인 루프 진입. 블로킹. Ctrl+C로 종료."""
        if self._ws_publisher is not None:
            self._ws_publisher.start()

        self._pipeline = VoicePipeline(
            detector=self._detector,
            stt=self._stt,
            on_text=self._on_text,
            extra_handlers={"stop": self._on_estop},
            state_machine=self._voice_state,
        )
        logger.info(f"coordinator ready. 현재 모드: {self._state.get()}")
        try:
            self._pipeline.run()
        finally:
            if self._ws_publisher is not None:
                self._ws_publisher.stop()

    def stop(self) -> None:
        if self._pipeline is not None:
            self._pipeline.stop()
