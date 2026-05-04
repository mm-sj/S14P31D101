"""Jabis 1호기 메인 오케스트레이터.

146 VoicePipeline → 139 ModeRouter → 132 v3 reason → 137 edge-tts 배선.

파이프라인:
    마이크 → openWakeWord("자비스") → Whisper STT → on_text(text)
                                                       ↓
                       mode.ModeRouter.route(text)
                           ├── Tier 1 keyword path → ModeState.set() + 확인 TTS
                           └── Tier 2/3 LLM path   → Ollama reason + action 처리 TTS
                                                       ↓
                       WSPublisher → 2호기로 status.mode 전파

v2 (S14P31D101-263): LCD SerialBridge 연동
  - ModeState 변경 → LCD display_update
  - VoiceState 전이 → LCD voice_event
  - E-Stop → LCD robot_signal (WSPublisher 수신 핸들러 경유)
  - LCD 터치 이벤트 → ModeState.set / WSPublisher.send_estop
"""

from __future__ import annotations

import asyncio
import logging
import tempfile
from pathlib import Path
from typing import Optional

# [START] BE Integration: 추가된 라이브러리
import os
import httpx
# [END] BE Integration

from lcd.serial_bridge import SerialBridge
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
        lcd_bridge: Optional[SerialBridge] = None,
        mode_state: ModeState = MODE_STATE,
    ) -> None:
        self._detector = detector
        self._stt = stt
        self._reasoner = reasoner
        self._router = router or ModeRouter(reasoner=reasoner, mode_state=mode_state)
        self._ws_publisher = ws_publisher
        self._lcd = lcd_bridge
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

        # LCD: STT 시작 → thinking 상태
        if self._lcd is not None:
            self._lcd.send_voice_event("start", "Listening...")

        try:
            result = self._router.route(text)
        except Exception as e:
            logger.error(f"router.route 예외: {e}")
            # LCD: 에러 시 voice 종료
            if self._lcd is not None:
                self._lcd.send_voice_event("end")
            return

        logger.info(
            f"route: path={result.path} tier={result.tier} "
            f"action={result.action} mode={result.mode} changed={result.mode_changed}"
        )

        # [START] BE Integration: 판단 결과(Action)를 백엔드로 비동기 전송
        if result.action not in ("speak_only", "unknown"):
            asyncio.create_task(self._relay_action_to_backend(result))
        # [END] BE Integration

        if result.tts_text:
            self._speak(result.tts_text)
        else:
            # TTS 없이 끝난 경우 LCD voice 종료
            if self._lcd is not None:
                self._lcd.send_voice_event("end")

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
        # LCD: TTS 재생 시작
        if self._lcd is not None:
            self._lcd.send_voice_event("speaking", text[:40])
        try:
            tmp = Path(tempfile.mktemp(suffix=".mp3"))
            asyncio.run(synthesize_to_file(text, tmp))
            play_file(tmp)
            tmp.unlink(missing_ok=True)
        except Exception as e:
            logger.error(f"TTS 실패: {e}")
        finally:
            self._voice_state.transition(VoiceState.IDLE)
            # LCD: TTS 종료
            if self._lcd is not None:
                self._lcd.send_voice_event("end")

    # [소연 수정 START] BE Integration: 액션 릴레이 함수 추가
    # BE로 판단된 액션 전송
    async def _relay_action_to_backend(self, result) -> None:
        """판단된 액션을 백엔드 API로 전송 (비동기)"""
        backend_host = os.getenv("BACKEND_HOST", "192.168.100.230")
        url = f"http://{backend_host}:8000/api/robot/command"
        
        payload = {
            "action": result.action,
            "target": result.match.target or "unknown",
            "params": {
                "description": f"Voice command: {result.tts_text}"
            }
        }
        
        # 만약 mode_switch라면 목적지 추가
        if result.action == "mode_switch" and result.mode:
            payload["params"]["destination"] = result.mode

        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.post(url, json=payload)
                if resp.status_code == 200:
                    logger.info(f"✅ 백엔드로 액션 전송 성공: {result.action}")
                else:
                    logger.error(f"❌ 백엔드 전송 실패 ({resp.status_code}): {resp.text}")
        except Exception as e:
            logger.error(f"❌ 백엔드 통신 오류: {e}")
    # [소연 수정 END] BE Integration

    def _on_mode_change_lcd(self, old: str, new: str, source: str) -> None:
        """ModeState 변경 → LCD display_update 전달."""
        if self._lcd is not None:
            self._lcd.send_display_update(mode=new, status="active", message="")

    def _on_task_status_lcd(self, status: str, target_object: str) -> None:
        """2호기 task_status 수신 → LCD display_update 전달.

        LCD status 매핑 (펌웨어 v2.6 drawMainPage 기준):
          executing → "Executing..."   (타일 하단 표시)
          complete  → "active"         (표시 없음, 정상 화면)
          failed    → "alert"          (헤더 빨간 + "! ALERT !")
          그 외     → "active"
        """
        if self._lcd is None:
            return
        lcd_status_map = {
            "executing": "Executing...",
            "complete":  "active",
            "failed":    "alert",
        }
        lcd_status = lcd_status_map.get(status, "active")
        message = target_object if status == "executing" and target_object else ""
        self._lcd.send_display_update(
            mode=self._state.get(),
            status=lcd_status,
            message=message,
        )

    def run(self) -> None:
        """메인 루프 진입. 블로킹. Ctrl+C로 종료."""
        if self._ws_publisher is not None:
            # LCD bridge가 있으면 2호기 arm_state "moving" / task_status 콜백 등록
            if self._lcd is not None:
                self._ws_publisher.set_on_robot_moving(
                    lambda: self._lcd.send_robot_signal("moving")
                )
                self._ws_publisher.set_on_task_status(self._on_task_status_lcd)
            self._ws_publisher.start()

        # LCD bridge 시작 + ModeState 구독
        if self._lcd is not None:
            self._lcd.start()
            self._state.subscribe(self._on_mode_change_lcd)
            # 현재 모드로 초기 화면 갱신
            self._lcd.send_display_update(mode=self._state.get(), status="active", message="")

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
            if self._lcd is not None:
                self._state.unsubscribe(self._on_mode_change_lcd)
                self._lcd.stop()
            if self._ws_publisher is not None:
                self._ws_publisher.stop()

    def stop(self) -> None:
        if self._pipeline is not None:
            self._pipeline.stop()
