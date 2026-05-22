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

import logging
import os
import threading
from typing import Optional

# [START] BE Integration: 추가된 라이브러리
import httpx
# [END] BE Integration

from lcd.serial_bridge import SerialBridge
from llm.reason import OllamaReasoner
from vision.posture.dismiss_ipc import is_dismiss_text, request_dismiss
from mode.router import ModeRouter
from mode.state import MODE_STATE, ModeState
from network.ws_publisher import WSPublisher
from tts.engine.player import play_file, speak
from tts.engine.pre_response import pick_pre_response_cached, pick_pre_response_deterministic
from voice.detector import MultiWakeWordDetector
from voice.stt_whisper import WhisperSTT
from voice.voice_pipeline import VoicePipeline
from voice.state import VoiceState, VoiceStateMachine

logger = logging.getLogger("coordinator")


def maybe_play_pre_response() -> bool:
    """S14P31D101-324: STT 결과 도착 직후 선응답 재생.

    ENV:
        TTS_PRE_RESPONSE=0           → 즉시 미실행 (False 반환). 기본 1.
        TTS_PRE_RESPONSE_DETERMINISTIC=1 → 첫 default 메시지 고정 (시연 일관성). 기본 0(무작위).

    Fallback (시연 안전성):
        - 캐시 누락 → warning + 미실행 (False 반환). 호출자는 그대로 reason() 진행.
        - play_file 예외 → warning + 미실행 (False 반환).

    Returns:
        bool: 실제 재생 수행 여부. False 면 호출자는 즉시 후속(LLM 호출) 진행.
    """
    if os.environ.get("TTS_PRE_RESPONSE", "1") == "0":
        return False
    deterministic = os.environ.get("TTS_PRE_RESPONSE_DETERMINISTIC", "0") != "0"
    try:
        if deterministic:
            text, cached = pick_pre_response_deterministic("default", index=0)
        else:
            text, cached = pick_pre_response_cached("default")
        if cached is None or not cached.exists():
            logger.warning(
                f"선응답 캐시 누락 (text={text!r}) — fallback (선응답 skip). "
                "`python -m tts.engine.generate_cache` 재실행 필요."
            )
            return False
        # S14P31D101-324 Phase 5 측정: pre_response 재생 시작/종료 timestamp 분리
        logger.info(f"pre_response: 재생 시작 (text={text!r})")
        play_file(cached)
        logger.info("pre_response: 재생 종료")
        return True
    except Exception as e:
        logger.warning(f"선응답 실패 (무시): {e}")
        return False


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
            logger.info("STT 결과 비어있음 → 못 알아들었다는 안내 재생")
            self._speak("네, 말씀해주세요.")
            return
        logger.info(f"STT → {text!r}")

        try:
            from system_heartbeat import post_event
            post_event(f'🎤 STT: "{text}"')
        except Exception:
            pass

        if self._ws_publisher is not None:
            self._ws_publisher.send_stt_command(text)

        # LCD: STT 시작 → thinking 상태
        if self._lcd is not None:
            self._lcd.send_voice_event("start", "Listening...")

        # 자세 알림 dismiss 감지 — LLM 경유 없이 즉시 처리
        if is_dismiss_text(text):
            request_dismiss()
            logger.info("자세 알림 dismiss 요청 기록 (1시간 비활성화)")

        # S14P31D101-324: 선응답 재생 (LLM ~2.6s 무음 구간 흡수). TTS_PRE_RESPONSE=0 으로 비활성.
        # 운영 동기 흐름 보존 — play_file 블로킹 0.3~0.5s 후 router.route 진입.
        maybe_play_pre_response()

        # S14P31D101-317: streaming + tts_text 조기 재생.
        # LLM 응답 중 tts_text 완성 즉시 콜백 발화 → 데몬 스레드로 _speak 시작.
        # _speak 는 블로킹이므로 streaming 루프 차단 회피 위해 별도 스레드 필요.
        # route() 반환 후 thread.join() 으로 TTS 종료까지 대기 → 다음 wake 받기 전 정상 정리.
        tts_state: dict[str, Any] = {"thread": None}

        def _early_tts(tts_text: str) -> None:
            if not tts_text:
                return
            t = threading.Thread(target=self._speak, args=(tts_text,), daemon=True)
            t.start()
            tts_state["thread"] = t

        try:
            result = self._router.route(text, context=self._fetch_objects_context(), on_tts_text=_early_tts)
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
        # STT 콜백은 워커 스레드 → asyncio 이벤트 루프 없음. 동기 호출을 데몬 스레드로 위임.
        if result.action not in ("speak_only", "unknown"):
            threading.Thread(
                target=self._relay_action_to_backend,
                args=(result,),
                daemon=True,
            ).start()
        # [END] BE Integration

        if tts_state["thread"] is not None:
            # 조기 재생이 이미 시작됨 → 자체 _speak 스킵 + 종료 대기.
            tts_state["thread"].join()
        elif result.tts_text:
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

        try:
            from system_heartbeat import post_event
            post_event(f"🛑 E-Stop 감지 ({keyword}, score={score:.2f})", level="warn")
        except Exception:
            pass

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
        """동기 TTS: 3-layer fallback (S14P31D101-327 옵션 B) 경유.

        - Layer 1 cache hit  → 사전 합성 wav 즉시 재생 (offline-safe)
        - Layer 2 cache miss → edge-tts 호출 (timeout 적용)
        - Layer 3 timeout    → 사전 캐싱된 fail message

        Whisper 전사 4~5s + LLM reason 수 초 + 이 TTS 4~5s가 직렬이다. 다음 발화는
        VoicePipeline이 on_text 반환 후 다시 wake 감지를 받아야 들어온다.
        """
        self._voice_state.transition(VoiceState.RESPONDING)
        # LCD: TTS 재생 시작
        if self._lcd is not None:
            self._lcd.send_voice_event("speaking", text[:40])
        try:
            logger.info("speak: 시작")
            speak(text)
            logger.info("speak: 종료")
        except Exception as e:
            logger.error(f"TTS 실패: {e}")
        finally:
            self._voice_state.transition(VoiceState.IDLE)
            # LCD: TTS 종료
            if self._lcd is not None:
                self._lcd.send_voice_event("end")

    # [소연 수정 START] BE Integration: 액션 릴레이 함수 추가
    def _fetch_objects_context(self) -> dict:
        """백엔드 /api/vision/perception 에서 현재 감지된 물체 목록을 가져와 context dict 반환.
        실패 시 빈 objects로 fallback — LLM 호출을 블로킹하지 않음."""
        backend_host = os.getenv("BACKEND_HOST", "192.168.100.230")
        try:
            resp = httpx.get(f"http://{backend_host}:8000/api/vision/perception", timeout=0.5)
            objects = resp.json().get("objects", [])
            names = [o.get("name") for o in objects if o.get("name")]
            return {"objects": names}
        except Exception:
            return {"objects": []}

    # BE로 판단된 액션 전송
    def _relay_action_to_backend(self, result) -> None:
        """판단된 액션을 백엔드 API로 전송 (동기, 데몬 스레드에서 실행)."""
        backend_host = os.getenv("BACKEND_HOST", "192.168.100.230")
        url = f"http://{backend_host}:8000/api/robot/command"

        target = "unknown"
        if result.llm_response:
            target = result.llm_response.get("target_object") or "unknown"
        payload = {
            "action": result.action,
            "target": target,
            "params": {
                "description": f"Voice command: {result.tts_text}"
            }
        }

        if result.action == "mode_switch" and result.mode:
            payload["target"] = result.mode
            payload["params"]["destination"] = result.mode
            payload["target"] = result.mode

        try:
            resp = httpx.post(url, json=payload, timeout=5.0)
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
