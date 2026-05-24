"""Jabis 1호기 음성 파이프라인 진입점.

부품 조립:
    MultiWakeWordDetector(jarvis tflite)
        + WhisperSTT(faster-whisper small CPU int8)
        + OllamaReasoner(prompt_v4 → 2호기 11434)
        + ModeRouter(reasoner)
        + WSPublisher(2호기 9000/ws)
        + SerialBridge(ESP32 LCD)
        ─→ Coordinator.run()  (블로킹, Ctrl+C 종료)

외부 의존성:
    - 2호기 Ollama 데몬 도달 가능 (OLLAMA_KEEP_ALIVE=0 권장)
    - 2호기 WS 서버 도달 가능 (없으면 best-effort, 1호기는 안 죽음)
    - Jabra 마이크/스피커 (sounddevice가 자동 탐색)
    - ESP32 LCD (USB Serial, 없으면 best-effort)
    - GUI 정지 상태 (LLM 메모리 8GB 제약)
"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import subprocess
import sys
from typing import Optional

from lcd.serial_bridge import SerialBridge
from llm.prompt_v4 import SYSTEM_PROMPT_V4
from system_heartbeat import start_heartbeat_thread
from llm.reason import DEFAULT_HOST, DEFAULT_MODEL, DEFAULT_PORT, OllamaReasoner
from mode.router import ModeRouter
from mode.state import MODE_STATE
from network.be_ws_client import BeWsClient
from network.ws_publisher import DEFAULT_URI as DEFAULT_WS_URI
from network.ws_publisher import WSPublisher
from pipeline.coordinator import Coordinator
from preflight import warm_start
from voice.detector import MultiWakeWordDetector
from voice.stt_whisper import WhisperSTT, load_hotwords_from_env

# 웨이크워드: openWakeWord 내장 hey_jarvis (tflite 원본, 영어, 고정밀)
# Jarvis 레퍼런스 프로젝트와 동일 설정 — ONNX 변환본 대비 score 0.5~0.9 안정적 트리거.
# stop_ko.onnx는 한 detector에서 tflite/onnx 혼합 불가로 일시 제거 (별도 백로그):
#   - stop_ko를 tflite로 재학습/변환, 또는
#   - jarvis(tflite) + stop_ko(onnx) 두 detector 병렬 운영
# 그동안 E-Stop은 LCD 터치 경로(on_estop)로 유지.
KEYWORD_MODELS = {
    "jarvis": "hey_jarvis",   # 내장 tflite 모델 (확장자 없음 = 내장)
}
THRESHOLDS = {
    "jarvis": 0.5,   # hey_jarvis 내장 모델 권장값 (Jarvis 프로젝트 동일)
}
COOLDOWNS = {
    "jarvis": 1.5,
}


def _find_jabra_alsa_card() -> Optional[int]:
    """/proc/asound/cards 에서 Jabra 카드 인덱스 동적 탐색.

    USB enumeration 순서/연결 포트에 따라 카드 번호가 바뀌므로 (1호기 실측 card 2)
    하드코딩 대신 이름 기반 매칭 필요.
    """
    try:
        with open("/proc/asound/cards", encoding="utf-8") as f:
            for line in f:
                # 형식: " 2 [USB            ]: USB-Audio - Jabra SPEAK 410 USB"
                if "Jabra" not in line:
                    continue
                stripped = line.lstrip()
                idx_str = stripped.split(" ", 1)[0]
                return int(idx_str)
    except Exception:
        pass
    return None


def _set_mic_gain() -> None:
    """Jabra mic capture volume을 운영값(5/7, 0dB)으로 강제.

    부팅 시 디폴트 2/7(-9dB)로 회귀하면 wake 인식률 급락
    (S14P31D101-312 베이스라인 1m 60%). 코드 진입 시점에서 강제하면
    재부팅·시연 당일 휘발 사고를 차단할 수 있다. amixer 부재/실패는
    경고만 남기고 진행 (운영자가 수동 점검).
    """
    log = logging.getLogger("main")
    card = _find_jabra_alsa_card()
    if card is None:
        log.warning("Jabra ALSA 카드를 찾지 못함 — mic gain 설정 스킵 (수동 확인 필요)")
        return
    try:
        subprocess.run(
            ["amixer", "-c", str(card), "sset", "Mic", "5"],
            check=True, capture_output=True, text=True,
        )
        log.info(f"Jabra mic capture volume set to 5/7 (0dB) on card {card}")
    except FileNotFoundError:
        log.warning("amixer not found — mic gain 설정 스킵 (수동 확인 필요)")
    except subprocess.CalledProcessError as e:
        msg = (e.stderr or e.stdout or "").strip()
        log.warning(f"amixer 실패 card={card} (rc={e.returncode}): {msg}")
    except Exception as e:
        log.warning(f"mic gain 설정 실패: {e}")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Jabis 1호기 음성 파이프라인")
    p.add_argument("--ollama-host", default=DEFAULT_HOST)
    p.add_argument("--ollama-port", type=int, default=DEFAULT_PORT)
    p.add_argument("--ollama-model", default=DEFAULT_MODEL,
                   help="2호기 Ollama 등록명. 131에서 q4_0+FA+ctx4096 채택본을 가리키게 둘 것.")
    p.add_argument("--ws-uri", default=DEFAULT_WS_URI,
                   help="2호기 WebSocket. status/stt_command/e_stop 발행. 도달 불가 시 best-effort.")
    p.add_argument("--whisper-size", default="small", choices=["tiny", "base", "small", "medium"])
    p.add_argument("--mic", type=int, default=None,
                   help="sounddevice 입력 인덱스. 생략 시 Jabra 자동 탐색.")
    p.add_argument("--lcd-port", default="/dev/ttyUSB0",
                   help="ESP32 LCD USB Serial 포트. 'none'이면 LCD 비활성화.")
    p.add_argument("--log-level", default="INFO",
                   choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    return p.parse_args()


def main() -> int:
    args = parse_args()

    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    log = logging.getLogger("main")

    # 시연용 콘솔 가독성 — 시끄러운 외부 모듈은 WARNING 이상만.
    for noisy in ("urllib3", "urllib3.connectionpool", "matplotlib",
                  "matplotlib.font_manager", "asyncio", "websockets"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    # S14P31D101-312: 부팅 휘발 방지를 위해 운영 진입 시 mic gain 강제 (5/7, 0dB)
    _set_mic_gain()

    log.info("detector 로딩 (openWakeWord, tflite hey_jarvis)")
    detector = MultiWakeWordDetector(
        keyword_models=KEYWORD_MODELS,
        thresholds=THRESHOLDS,
        cooldowns=COOLDOWNS,
        inference_framework="tflite",  # Jarvis 레퍼런스와 동일 — 원본 tflite hey_jarvis
    )

    hotwords = load_hotwords_from_env()
    # S14P31D101-314: device=None → STT_DEVICE 환경변수 토글 (기본 "cpu", 321 spike 후 "cuda")
    # Phase 4 결정: beam_size=1 + vad_filter_internal=True 는 __init__ default 로 반영됨
    _stt_device = os.environ.get("STT_DEVICE", "cpu")
    log.info(f"WhisperSTT 로딩 (size={args.whisper_size}, device={_stt_device}+int8, "
             f"hotwords={'on(' + str(len(hotwords.split())) + ' words)' if hotwords else 'off'})")
    stt = WhisperSTT(
        model_size=args.whisper_size,
        device=None,  # S14P31D101-314: STT_DEVICE 환경변수 토글
        compute_type="int8",
        language="ko",
        rule1_min_trailing_silence=3.0,  # S14P31D101-308 spike 권고: 1.2 → 3.0 (skipped_empty 결함 해소)
        hotwords=hotwords,  # S14P31D101-310: STT_HOTWORDS 환경변수 (default = hotwords_310_whisper.txt)
    )

    log.info(f"OllamaReasoner: {args.ollama_host}:{args.ollama_port} model={args.ollama_model}")
    reasoner = OllamaReasoner(
        host=args.ollama_host,
        port=args.ollama_port,
        model=args.ollama_model,
        system_prompt=SYSTEM_PROMPT_V4,
    )

    # S14P31D101-324: STT/LLM/TTS cold-start 흡수. WARMSTART=0 으로 비활성화 가능.
    warm_result = warm_start(
        stt, reasoner,
        enable=os.environ.get("WARMSTART", "1") != "0",
    )
    log.info(f"warm-start: {warm_result}")

    router = ModeRouter(reasoner=reasoner)

    log.info(f"WSPublisher → {args.ws_uri}")
    ws_publisher = WSPublisher(uri=args.ws_uri)

    # LCD SerialBridge (ESP32 ILI9488)
    lcd_bridge = None
    if args.lcd_port.lower() != "none":
        log.info(f"LCD SerialBridge → {args.lcd_port}")

        # LCD 터치 → 음성/FE 와 같은 BE 진입점(/api/robot/mode) 으로 통합.
        # 단순 MODE_STATE.set 만으로는 BE 가 status 타입을 처리 안 해서 (server.py
        # broadcast 분기 누락 → BE jetson_bridge.status 핸들러 dead code) DB 저장,
        # ACT 트리거(run_mode_sequence), FE 모드 갱신이 전부 누락됨.
        # MODE_STATE.set 은 즉각적 LCD 화면 피드백용으로 유지하고, 추가로 BE 호출.
        _backend_host = os.environ.get("BACKEND_HOST", "192.168.10.2")
        _be_mode_url = f"http://{_backend_host}:8000/api/robot/mode"

        def _on_lcd_touch(mode: str) -> None:
            MODE_STATE.set(mode, source="lcd_touch")  # 로컬 즉시 갱신 + 로컬 LCD 리스너 발동

            def _post_to_be() -> None:
                try:
                    import httpx
                    with httpx.Client(timeout=5.0) as client:
                        resp = client.post(_be_mode_url, json={"mode": mode})
                    if resp.status_code == 200:
                        log.info(f"LCD 터치 → BE /api/robot/mode {mode} OK")
                    else:
                        log.warning(f"LCD 터치 → BE /api/robot/mode {mode} 실패 (status={resp.status_code})")
                except Exception as e:
                    log.warning(f"LCD 터치 → BE /api/robot/mode 에러: {e}")

            import threading
            threading.Thread(target=_post_to_be, daemon=True).start()

        lcd_bridge = SerialBridge(
            port=args.lcd_port,
            on_touch_event=_on_lcd_touch,
            on_estop=lambda: ws_publisher.send_estop(reason="LCD Touch E-Stop"),
            on_estop_resume=lambda: ws_publisher.send_estop_resume(),
        )
        lcd_bridge.start()

        # BE → 1호기 채널: 웹 UI E-Stop / 음성 E-Stop(2호기 경유) 이 BE 로 도달했을 때
        # 1호기 LCD 화면을 갱신하기 위해 `/ws/device` 구독.
        # LCD 펌웨어 v2.6 drawMainPage 의 documented status 사용 — alert(빨간 헤더) / active(정상).
        #
        # mode_change 도 동일 채널로 수신 — FE 클릭 경로에서 1호기 MODE_STATE 가
        # 동기되지 않아 vision_to_server.py focus 가드가 통과 안 되던 결함을 메움.
        # LCD 터치/음성 경로는 MODE_STATE.set 을 먼저 호출 후 BE 를 거치므로,
        # BE echo 가 돌아왔을 때 set() 은 same-mode no-op 으로 안전하게 흡수됨.
        def _on_be_mode_change(new_mode: str) -> None:
            try:
                MODE_STATE.set(new_mode, source="be_ws")
            except ValueError as e:
                log.warning(f"BE mode_change 무시 (invalid): {e}")

        be_ws_client = BeWsClient(
            on_estop=lambda: lcd_bridge.send_display_update(
                mode=MODE_STATE.get(), status="alert", message="E-STOP"
            ),
            on_estop_resume=lambda: lcd_bridge.send_display_update(
                mode=MODE_STATE.get(), status="active", message=""
            ),
            on_mode_change=_on_be_mode_change,
        )
        lcd_bridge.start()

        # j2 task_status broadcast → LCD 연동: executing=E-Stop 화면, 그 외=메뉴 복귀
        ws_publisher.set_on_task_status(
            lambda status, target: lcd_bridge.send_robot_signal(
                "moving" if status == "executing" else "idle"
            )
        )

        be_ws_client.start()
    else:
        log.info("LCD 비활성화 (--lcd-port=none)")
        be_ws_client = None

    # BE SystemLog 용 heartbeat (LCD/Audio 연결 상태) — BACKEND_HOST 미설정 시 no-op
    start_heartbeat_thread(lcd_bridge)

    # 모드 변경 → FE SystemLog. listener 는 set() 의 락 해제 후 호출되므로 deadlock 안전.
    _SOURCE_LABEL = {"lcd_touch": "터치", "keyword": "음성", "llm": "AI"}
    def _on_mode_change(old: str, new: str, source: str) -> None:
        # post_event 는 동기 HTTP (timeout 0.5s) — listener 체인 블록 방지 위해 별도 스레드.
        import threading
        msg = f"🎚 모드 변경: {old} → {new} ({_SOURCE_LABEL.get(source, source)})"
        threading.Thread(
            target=lambda: __import__("system_heartbeat").post_event(msg),
            daemon=True,
        ).start()
    MODE_STATE.subscribe(_on_mode_change)

    coord = Coordinator(
        detector=detector,
        stt=stt,
        reasoner=reasoner,
        router=router,
        ws_publisher=ws_publisher,
        lcd_bridge=lcd_bridge,
    )

    def _sigterm(signum, frame):
        log.info(f"signal {signum} → coordinator stop")
        coord.stop()
        sys.exit(0)

    signal.signal(signal.SIGTERM, _sigterm)

    log.info("coordinator.run() 진입 — Ctrl+C 로 종료")
    try:
        coord.run()
    except KeyboardInterrupt:
        log.info("KeyboardInterrupt")
    return 0


if __name__ == "__main__":
    sys.exit(main())
