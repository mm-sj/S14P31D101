"""1호기 Front 카메라(D405) 자세 판정 → 2호기 서버 전송.

D405로 자세 판정을 수행하고 결과를 2호기 서버(WS) 및 BE(REST)로 전송합니다.
Top 카메라(D456) + YOLO는 2호기에서 top_to_server.py 로 처리합니다.

환경변수:
- BACKEND_HOST: 2호기 WS 호스트 (default: 192.168.100.230) — --server 의 기본값에 반영

실행:
    uv run python scripts/vision_to_server.py --be-url http://192.168.10.2:8000
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import time
import argparse
import logging
import threading
from datetime import datetime, timezone
import requests

_BACKEND_HOST = os.getenv("BACKEND_HOST", "192.168.100.230")

from vision.posture.trigger_policy import TriggerPolicy, AlertEvent
from vision.posture.dismiss_ipc import DismissWatcher

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("VisionPipeline")

for _noisy in ("urllib3", "urllib3.connectionpool", "matplotlib",
               "matplotlib.font_manager", "asyncio", "websockets"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)

from network.client import JabisClient
from vision.be_uploader import start_upload_worker, enqueue_frame

_frame_upload_queue = None


def _build_posture_for_ws(result) -> dict:
    """PostureResult → 2호기 WS perception.posture 필드.

    fo.get(key, default) 는 키가 None 인 경우 default 를 안 쓴다 — compute_forward_offset
    이 거리 계산 실패 시 dict 에 None 으로 채우므로 명시적 None→0.0 변환 필요.
    """
    fo = result.forward_offset_metrics or {}
    fm = result.face_metrics
    fo_value = fo.get("forward_offset")
    if fo_value is None:
        fo_value = 0.0
    return {
        "forward_offset_m": round(float(fo_value), 4),
        "neck_duration_min": 0,
        "main_status": result.main_status,
        "cva_mp_mean_deg": round(float(result.cva_mp_mean_deg or 0.0), 2),
        "drowsy": {
            "is_eyes_closed": fm.is_eyes_closed if fm else False,
            "ear": round(fm.ear, 3) if fm else 0.0,
        },
    }


def _build_posture_for_be(result) -> dict:
    """PostureResult → BE POST /api/posture/update 요청 본문."""
    fm = result.face_metrics
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "main_status": result.main_status,
        "main_mode": result.main_mode,
        "pitch_deg": round(float(result.pitch_deg), 2) if result.pitch_deg is not None else None,
        "cva_mp_mean_deg": round(float(result.cva_mp_mean_deg), 2) if result.cva_mp_mean_deg is not None else None,
        "lean_deg": round(float(result.lean_deg), 2) if result.lean_deg is not None else None,
        "delta_pitch": round(float(result.delta_pitch), 2) if result.delta_pitch is not None else None,
        "delta_cva": round(float(result.delta_cva), 2) if result.delta_cva is not None else None,
        "calibrated": not result.calibration_just_completed and result.delta_pitch is not None,
        "is_drowsy": fm.is_eyes_closed if fm else None,
        "ear_value": round(fm.ear, 3) if fm else None,
    }


def _handle_alert(event: AlertEvent, be_url: str) -> None:
    """알림 단계별 처리 — TTS 재생 + 2단계 이상은 BE 팔 액션 요청."""
    logger.warning("자세 알림 발동 (level=%d): %s", event.level, event.message)

    # FE SystemLog 알림 — wake/E-Stop/모드변경과 동일 패턴(post_event → BE → WS broadcast).
    try:
        from system_heartbeat import post_event
        post_event(f"[거북목 알림] (level={event.level}): {event.message}", level="warn")
    except Exception:
        pass

    from mode.state import MODE_STATE
    if MODE_STATE.get() == "focus":
        try:
            import asyncio
            import tempfile
            from pathlib import Path as _Path
            from tts.engine.engine import synthesize_to_file
            from tts.engine.player import play_file

            tmp = _Path(tempfile.mktemp(suffix=".mp3"))
            asyncio.run(synthesize_to_file(event.message, tmp))
            play_file(tmp)
            tmp.unlink(missing_ok=True)
        except Exception as e:
            logger.error("자세 알림 TTS 실패: %s", e)

        if event.level >= 2:
            try:
                import subprocess, sys
                subprocess.Popen([sys.executable, str(Path(__file__).parent / "actions" / "tap_the_desk.py")])
                logger.info("거북목 2단계 — tap_the_desk 실행")
            except Exception as e:
                logger.warning("tap_the_desk 실행 실패: %s", e)


def _handle_drowsy_tap(event: AlertEvent, be_url: str) -> None:
    """졸음 감지 → LLM 우회, BE에 tap 액션 즉시 요청. focus 모드에서만 동작."""
    from mode.state import MODE_STATE

    if MODE_STATE.get() != "focus":
        logger.info("졸음 감지됐으나 focus 모드가 아님 (현재=%s), tap 스킵", MODE_STATE.get())
        return

    logger.warning("졸음 tap 트리거 발동: %s", event.message)

    # FE SystemLog 알림 — _handle_alert 와 동일 패턴.
    try:
        from system_heartbeat import post_event
        post_event(f"[졸음 감지] (level={event.level}): {event.message}", level="warn")
    except Exception:
        pass

    try:
        import asyncio
        import tempfile
        from pathlib import Path as _Path
        from tts.engine.engine import synthesize_to_file
        from tts.engine.player import play_file

        tmp = _Path(tempfile.mktemp(suffix=".mp3"))
        asyncio.run(synthesize_to_file(event.message, tmp))
        play_file(tmp)
        tmp.unlink(missing_ok=True)
    except Exception as e:
        logger.error("졸음 TTS 실패: %s", e)

    if be_url:
        try:
            resp = requests.post(
                f"{be_url}/api/robot/command",
                json={
                    "action": "tap",
                    "target": "none",
                    "arm": "right",
                    "params": {"description": event.message},
                },
                timeout=3.0,
            )
            if resp.status_code == 200:
                logger.info("졸음 tap BE 요청 성공 (status=200)")
            else:
                logger.warning(
                    "졸음 tap BE 요청 비정상 응답: status=%d body=%s",
                    resp.status_code, resp.text[:200],
                )
        except Exception as e:
            logger.warning("졸음 tap BE 요청 실패: %s", e)


def _push_posture_to_be(be_url: str, payload: dict) -> None:
    try:
        resp = requests.post(f"{be_url}/api/posture/update", json=payload, timeout=2.0)
        if resp.status_code != 200:
            logger.warning("BE posture push 실패: status=%d", resp.status_code)
    except Exception as e:
        logger.warning("BE posture push 에러: %s", e)


def _start_posture_thread(posture_lock: threading.Lock, posture_store: list, be_url: str = "", config_path: "Path | None" = None) -> bool:
    """D405Camera + (옵션) PostureEngine을 데몬 스레드로 시작.

    PostureEngine import/init 실패해도 D405Camera만 연결되면 Front 영상 업로드는 계속됨.
    Returns: PostureEngine 가동 성공 시 True.
    """
    try:
        from vision.vision_D405_camera import D405Camera
    except ImportError as e:
        logger.warning("D405Camera 임포트 실패, Front 영상/자세 모두 비활성화: %s", e)
        return False

    try:
        cam405 = D405Camera()
        cam405.start()
    except Exception as e:
        logger.warning("D405 카메라 연결 실패, Front 영상/자세 비활성화: %s", e)
        return False

    engine = None
    policy = TriggerPolicy(config_path=config_path)
    dismiss_watcher = DismissWatcher()
    try:
        from vision.posture.engine import PostureEngine
        engine = PostureEngine(cam405)
        engine.start_calibration(time.monotonic())
        logger.info("D405 PostureEngine 시작 (YOLO 로드 완료, MediaPipe 대기 중...)")
    except Exception as e:
        logger.warning("PostureEngine init 실패 (Front 영상 업로드만 계속): %s", e)

    def _loop():
        last_upload_time = 0.0
        upload_interval = 0.067  # 15fps
        last_mode = None
        try:
            while True:
                frame = cam405.read()
                if frame is None:
                    time.sleep(0.033)
                    continue
                now = time.monotonic()

                if now - last_upload_time >= upload_interval:
                    enqueue_frame(_frame_upload_queue, "front", getattr(frame, "color", None))
                    last_upload_time = now

                if engine is None:
                    continue

                from mode.state import MODE_STATE
                current_mode = MODE_STATE.get()

                # focus/movie 진입 시 MediaPipe lazy init + 캘리브레이션
                if current_mode in ("focus", "movie") and last_mode not in ("focus", "movie"):
                    try:
                        engine.enable_mediapipe()
                        engine.start_calibration(now)
                        logger.info("MediaPipe 활성화 (캘리브레이션 중...)")
                        if current_mode == "focus":
                            try:
                                import asyncio, tempfile
                                from pathlib import Path as _Path
                                from tts.engine.engine import synthesize_to_file
                                from tts.engine.player import play_file
                                _msg = "자세 측정을 시작합니다. 잠시 바른 자세를 유지해 주세요."
                                _tmp = _Path(tempfile.mktemp(suffix=".mp3"))
                                asyncio.run(synthesize_to_file(_msg, _tmp))
                                play_file(_tmp)
                                _tmp.unlink(missing_ok=True)
                            except Exception as e:
                                logger.warning("캘리브레이션 시작 TTS 실패: %s", e)
                    except Exception as e:
                        logger.warning("MediaPipe 활성화 실패: %s", e)

                # focus/movie 벗어나면 MediaPipe 해제
                if current_mode not in ("focus", "movie") and last_mode in ("focus", "movie"):
                    engine.disable_mediapipe()
                    policy.reset()
                    logger.info("MediaPipe 비활성화 (모드=%s)", current_mode)

                last_mode = current_mode

                # focus/movie 모드 아닐 때 추론 스킵 — 업로드 루프 블로킹 방지
                if current_mode not in ("focus", "movie"):
                    continue

                result = engine.process(frame, now)
                if result is not None:
                    if result.calibration_just_completed:
                        try:
                            from mode.state import MODE_STATE
                            if MODE_STATE.get() == "focus":
                                import asyncio, tempfile
                                from pathlib import Path as _Path
                                from tts.engine.engine import synthesize_to_file
                                from tts.engine.player import play_file
                                _msg = "자세 기준이 설정되었습니다. 자세 감지를 시작합니다."
                                _tmp = _Path(tempfile.mktemp(suffix=".mp3"))
                                asyncio.run(synthesize_to_file(_msg, _tmp))
                                play_file(_tmp)
                                _tmp.unlink(missing_ok=True)
                        except Exception as e:
                            logger.warning("캘리브레이션 완료 TTS 실패: %s", e)
                    with posture_lock:
                        posture_store[0] = _build_posture_for_ws(result)
                        posture_store[1] = _build_posture_for_be(result)

                    if dismiss_watcher.check(now):
                        policy.dismiss(now)
                        logger.info("자세 알림 1시간 비활성화 (dismiss 요청 감지)")

                    is_eyes_closed = result.face_metrics.is_eyes_closed if result.face_metrics else False
                    if current_mode in ("focus", "movie"):
                        event = policy.update(result.main_status, now, is_eyes_closed=is_eyes_closed)
                    else:
                        policy.reset()
                        event = None
                    if event:
                        if event.reason == "drowsy" and event.level >= 2:
                            _handle_drowsy_tap(event, be_url)
                        else:
                            _handle_alert(event, be_url)

                    if logger.isEnabledFor(logging.DEBUG):
                        logger.debug("posture=%s 누적=%.1f분", result.main_status, policy.accumulated_min)
        except Exception as e:
            logger.error("D405 loop 에러: %s", e, exc_info=True)
        finally:
            if engine is not None:
                engine.close()
            cam405.stop()

    threading.Thread(target=_loop, daemon=True, name="d405-loop").start()
    return engine is not None


def main():
    parser = argparse.ArgumentParser("Jabis Front Camera / Posture Pipeline (1호기)")
    parser.add_argument("--server", default=f"ws://{_BACKEND_HOST}:9000/ws",
                        help="2호기 웹소켓 주소 (env: BACKEND_HOST 로 host override 가능)")
    parser.add_argument("--be-url", default="", help="BE 주소 (예: http://192.168.10.2:8000)")
    parser.add_argument("--posture-interval", type=float, default=15.0, help="자세 데이터 전송 주기 초 (기본 15)")
    parser.add_argument("--config", default="", help="자세 트리거 설정 파일 경로 (기본: config/posture_thresholds.yaml)")
    args = parser.parse_args()

    be_url = args.be_url.rstrip("/")
    if not be_url:
        logger.warning("--be-url 미설정: BE posture push 비활성화.")

    global _frame_upload_queue
    _frame_upload_queue = start_upload_worker(be_url)

    logger.info(f"서버({args.server}) 연결 준비 중...")
    client = JabisClient(uri=args.server)
    client.start()
    time.sleep(2)

    posture_lock = threading.Lock()
    posture_store: list = [None, None]
    from pathlib import Path as _Path
    config_path = _Path(args.config) if args.config else None
    posture_enabled = _start_posture_thread(posture_lock, posture_store, be_url, config_path=config_path)
    if not posture_enabled:
        logger.info("자세 전송 비활성화 상태로 계속합니다.")

    from mode.state import MODE_STATE
    logger.info("Front 카메라 파이프라인 시작.")
    last_posture_time = 0.0

    try:
        while True:
            current_time = time.time()
            if posture_enabled and current_time - last_posture_time >= args.posture_interval:
                with posture_lock:
                    ws_posture = posture_store[0]
                    be_posture = posture_store[1]

                client.send_full_perception(objects=[], posture=ws_posture)
                status = ws_posture.get("main_status", "none") if ws_posture else "캘리브레이션 중"
                logger.info(f"자세 WS 전송 완료 (status={status})")

                if be_url and be_posture and MODE_STATE.get() in ("focus", "movie"):
                    _push_posture_to_be(be_url, be_posture)
                    logger.info(f"자세 BE push 완료 (main_status={be_posture.get('main_status')})")

                last_posture_time = current_time

            time.sleep(0.5)
    except KeyboardInterrupt:
        logger.info("종료 중... (Ctrl+C)")
    finally:
        logger.info("모든 자원이 해제되었습니다.")


if __name__ == "__main__":
    main()
