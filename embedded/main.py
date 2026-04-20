"""DeskMate 1호기 프로덕션 진입점 (139 통합).

마이크 → 웨이크워드 '자비스' → Whisper STT → 모드 판별 → (Ollama + TTS) → WS 발행.

실행:
    cd /home/gunho/S14P31D101/embedded
    uv run python main.py

    # 옵션
    uv run python main.py --mode movie
    uv run python main.py --host 192.168.10.2 --no-ws
    uv run python main.py --ws-uri ws://192.168.10.2:9000/ws
"""

from __future__ import annotations

import argparse
import logging

from llm.prompt_v3 import SYSTEM_PROMPT_V3
from llm.reason import OllamaReasoner
from mode.state import MODE_STATE, VALID_MODES
from network.ws_publisher import WSPublisher
from pipeline.coordinator import Coordinator
from voice.detector import MultiWakeWordDetector
from voice.stt_whisper import WhisperSTT

WAKE_MODELS = {"jarvis": "jarvis_ko.onnx"}
WAKE_THRESHOLDS = {"jarvis": 0.6}
WAKE_COOLDOWNS = {"jarvis": 1.5}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="focus", choices=sorted(VALID_MODES),
                    help="초기 모드 (기본 focus)")
    ap.add_argument("--host", default="192.168.10.2",
                    help="Ollama 2호기 호스트")
    ap.add_argument("--ws-uri", default="ws://192.168.10.2:9000/ws",
                    help="WS publisher 대상 (2호기 network/server.py)")
    ap.add_argument("--no-ws", action="store_true",
                    help="WS publisher 비활성화")
    args = ap.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s [%(levelname)s] %(message)s",
    )
    log = logging.getLogger("main")

    if args.mode != MODE_STATE.get():
        MODE_STATE.set(args.mode, source="init")
    log.info(f"초기 모드: {MODE_STATE.get()}")

    log.info("detector 로드 (openWakeWord jarvis)...")
    detector = MultiWakeWordDetector(
        keyword_models=WAKE_MODELS,
        thresholds=WAKE_THRESHOLDS,
        cooldowns=WAKE_COOLDOWNS,
    )

    log.info("Whisper STT 로드 (small int8 CPU, ko)...")
    stt = WhisperSTT(model_size="small", device="cpu", compute_type="int8", language="ko")

    log.info(f"Ollama reasoner: http://{args.host}:11434 (prompt v3)")
    reasoner = OllamaReasoner(host=args.host, system_prompt=SYSTEM_PROMPT_V3)

    publisher = None if args.no_ws else WSPublisher(uri=args.ws_uri)

    coord = Coordinator(
        detector=detector,
        stt=stt,
        reasoner=reasoner,
        ws_publisher=publisher,
    )
    log.info("준비 완료. '자비스' 뒤에 명령을 말하세요. Ctrl+C 로 종료.")
    try:
        coord.run()
    except KeyboardInterrupt:
        log.info("중단됨")
        coord.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
