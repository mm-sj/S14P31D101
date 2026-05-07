"""카메라 ↔ 1호기(클라이언트) ↔ 2호기(서버) 실시간 비전 파이프라인.

D456으로 YOLO 객체 인식, D405로 자세 판정을 수행하고
결과를 2호기 서버(WS) 및 BE(REST)로 전송합니다.

환경변수 (S14P31D101-307):
- BACKEND_HOST: 2호기 WS 호스트 (default: 192.168.100.230) — --server 의 기본값에 반영

실행:
    # SSH 환경 (디스플레이 없음, 젯슨 프로덕션)
    uv run python scripts/vision_to_server.py

    # BE URL 지정 (자세 데이터 push)
    uv run python scripts/vision_to_server.py --be-url http://192.168.100.100:8000

    # 서버 IP를 환경변수로 지정 (또는 --server 직접)
    BACKEND_HOST=192.168.0.16 uv run python scripts/vision_to_server.py

    # 카메라 높이·자세 전송 주기 조정
    uv run python scripts/vision_to_server.py --cam-h 0.53 --posture-interval 10
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# scripts/ 안에서 실행해도 embedded/ 루트를 항상 찾을 수 있도록
sys.path.insert(0, str(Path(__file__).parent.parent))

import time
import argparse
import logging

# S14P31D101-307: BACKEND_HOST 환경변수로 default override 가능
_BACKEND_HOST = os.getenv("BACKEND_HOST", "192.168.100.230")
import threading
import queue
from datetime import datetime, timezone
import requests
import cv2

from vision.vision_camera import RealsenseCamera, draw_detections, np
from vision.vision_detector import YoloDetector
from network.client import JabisClient
from vision.posture.trigger_policy import TriggerPolicy, AlertEvent
from vision.posture.dismiss_ipc import DismissWatcher

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("VisionPipeline")


# ── BE frame upload (비동기 worker 분리) ──
# 카메라 캡처 루프가 BE 응답을 기다리지 않도록, drop-latest 큐(maxsize=1) +
# 데몬 worker thread 1개로 분리. BE 다운/지연시에도 캡처/YOLO/자세 분석은 무영향.
_frame_upload_queue: queue.Queue | None = None


def _upload_frame_to_be(be_url: str, camera_id: str, jpeg_bytes: bytes) -> None:
    """BE POST /api/vision/upload/{camera_id}. 실패는 debug 만, raise 안 함."""
    try:
        resp = requests.post(
            f"{be_url}/api/vision/upload/{camera_id}",
            files={"file": (f"{camera_id}.jpg", jpeg_bytes, "image/jpeg")},
            timeout=0.5,
        )
        if resp.status_code != 200:
            logger.debug("BE frame upload 실패 (%s): status=%d", camera_id, resp.status_code)
    except Exception as e:
        logger.debug("BE frame upload 에러 (%s): %s", camera_id, e)


def _frame_upload_worker_loop(be_url: str, q: queue.Queue) -> None:
    """큐에서 (camera_id, jpeg) 받아 BE에 POST. 데몬 스레드 본체."""
    while True:
        camera_id, jpeg_bytes = q.get()
        _upload_frame_to_be(be_url, camera_id, jpeg_bytes)


def _start_frame_upload_worker(be_url: str) -> queue.Queue | None:
    """전역 frame upload worker thread를 한 번만 시작. be_url 비어있으면 None."""
    global _frame_upload_queue
    if not be_url:
        return None
    if _frame_upload_queue is not None:
        return _frame_upload_queue
    q: queue.Queue = queue.Queue(maxsize=1)
    threading.Thread(
        target=_frame_upload_worker_loop,
        args=(be_url, q),
        daemon=True,
        name="frame-upload-worker",
    ).start()
    _frame_upload_queue = q
    logger.info("Frame upload worker thread 시작 (be_url=%s)", be_url)
    return q


def _enqueue_frame(q: queue.Queue | None, camera_id: str, frame_bgr) -> None:
    """frame_bgr를 JPEG(quality=80)로 인코딩해 큐에 put. 가득차면 옛 거 버리고 최신만 유지."""
    if q is None or frame_bgr is None:
        return
    try:
        ok, jpeg = cv2.imencode(".jpg", frame_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
    except Exception as e:
        logger.debug("JPEG 인코딩 실패 (%s): %s", camera_id, e)
        return
    if not ok:
        return
    item = (camera_id, jpeg.tobytes())
    try:
        q.put_nowait(item)
    except queue.Full:
        try:
            q.get_nowait()
        except queue.Empty:
            pass
        try:
            q.put_nowait(item)
        except queue.Full:
            pass


def _build_posture_for_ws(result) -> dict:
    """PostureResult → 2호기 WS perception.posture 필드.

    docs/07 §2 스키마 기준 + 판정 status, CVA 추가.
    """
    fo = result.forward_offset_metrics or {}
    fm = result.face_metrics
    return {
        "forward_offset_m": round(float(fo.get("forward_offset", 0.0)), 4),
        "neck_duration_min": 0,
        "main_status": result.main_status,
        "cva_mp_mean_deg": round(float(result.cva_mp_mean_deg or 0.0), 2),
        "drowsy": {
            "is_eyes_closed": fm.is_eyes_closed if fm else False,
            "ear": round(fm.ear, 3) if fm else 0.0,
        },
    }


def _build_posture_for_be(result) -> dict:
    """PostureResult → BE POST /api/posture/update 요청 본문.

    api_contract §8.1 스키마 준수.
    """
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
    }


def _handle_alert(event: AlertEvent, be_url: str) -> None:
    """알림 단계별 처리 — TTS 재생 + 2단계 이상은 BE 팔 액션 요청."""
    logger.warning("자세 알림 발동 (level=%d): %s", event.level, event.message)

    # TTS 직접 재생 (1호기 스피커)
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

    # 2단계 이상: BE에 물병 밀기 액션 요청
    if event.level >= 2 and be_url:
        try:
            requests.post(
                f"{be_url}/api/robot/command",
                json={"action": "push_bottle", "target": "bottle", "params": {}},
                timeout=3.0,
            )
        except Exception as e:
            logger.warning("자세 알림 BE 액션 요청 실패: %s", e)


def _handle_drowsy_tap(event: AlertEvent, be_url: str) -> None:
    """졸음 감지 → LLM 우회, BE에 tap 액션 즉시 요청. focus 모드에서만 동작."""
    from mode.state import MODE_STATE

    if MODE_STATE.get() != "focus":
        logger.info("졸음 감지됐으나 focus 모드가 아님 (현재=%s), tap 스킵", MODE_STATE.get())
        return

    logger.warning("졸음 tap 트리거 발동: %s", event.message)

    # TTS 재생 (1호기 스피커)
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

    # BE에 tap 액션 직접 요청 (LLM 우회)
    if be_url:
        try:
            requests.post(
                f"{be_url}/api/robot/command",
                json={
                    "action": "tap",
                    "target": "none",
                    "arm": "right",
                    "params": {"description": event.message},
                },
                timeout=3.0,
            )
        except Exception as e:
            logger.warning("졸음 tap BE 요청 실패: %s", e)


def _push_posture_to_be(be_url: str, payload: dict) -> None:
    """BE POST /api/posture/update 호출. 실패 시 warn만."""
    try:
        resp = requests.post(
            f"{be_url}/api/posture/update",
            json=payload,
            timeout=2.0,
        )
        if resp.status_code != 200:
            logger.warning("BE posture push 실패: status=%d", resp.status_code)
    except Exception as e:
        logger.warning("BE posture push 에러: %s", e)


def _start_posture_thread(posture_lock: threading.Lock, posture_store: list, be_url: str = "") -> bool:
    """D405Camera + (옵션) PostureEngine을 데몬 스레드로 시작.

    PostureEngine import/init 실패해도 D405Camera만 연결되면 Front 영상 업로드는 계속됨
    (FE 대시보드 Front 슬롯 살림). 자세 분석만 비활성화.

    posture_store[0]: WS용 dict (간략)
    posture_store[1]: BE용 dict (상세)
    Returns: PostureEngine 가동 성공 시 True (자세 BE push 가능). D405 자체가 안 잡히면 False.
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

    # PostureEngine은 best-effort — import/init 실패해도 frame upload는 살림
    engine = None
    policy = None
    dismiss_watcher = None
    try:
        from vision.posture.engine import PostureEngine
        engine = PostureEngine(cam405)
        engine.start_calibration(time.monotonic())
        policy = TriggerPolicy()
        dismiss_watcher = DismissWatcher()
        logger.info("D405 PostureEngine 시작 (캘리브레이션 중...)")
    except Exception as e:
        logger.warning("PostureEngine init 실패 (Front 영상 업로드만 계속): %s", e)

    def _loop():
        last_upload_time = 0.0
        upload_interval = 0.2  # 5fps
        try:
            while True:
                frame = cam405.read()
                if frame is None:
                    time.sleep(0.033)
                    continue
                now = time.monotonic()

                # Front 영상 업로드 (PostureEngine 가동 여부와 무관)
                if now - last_upload_time >= upload_interval:
                    _enqueue_frame(_frame_upload_queue, "front", getattr(frame, "color", None))
                    last_upload_time = now

                if engine is None:
                    continue  # 자세 분석 비활성화 — frame upload만 진행

                result = engine.process(frame, now)
                if result is not None:
                    with posture_lock:
                        posture_store[0] = _build_posture_for_ws(result)
                        posture_store[1] = _build_posture_for_be(result)

                    # dismiss 요청 체크 (coordinator "괜찮아" 등 발화)
                    if dismiss_watcher.check(now):
                        policy.dismiss(now)
                        logger.info("자세 알림 1시간 비활성화 (dismiss 요청 감지)")

                    # 트리거 정책 업데이트 — 자세 30분 누적 / 졸음 10+10초
                    is_eyes_closed = result.face_metrics.is_eyes_closed if result.face_metrics else False
                    event = policy.update(result.main_status, now, is_eyes_closed=is_eyes_closed)
                    if event:
                        if event.reason == "drowsy" and event.level >= 2:
                            _handle_drowsy_tap(event, be_url)
                        else:
                            _handle_alert(event, be_url)

                    if logger.isEnabledFor(logging.DEBUG):
                        logger.debug(
                            "posture=%s 누적=%.1f분",
                            result.main_status,
                            policy.accumulated_min,
                        )
        except Exception as e:
            logger.error("D405 loop 에러: %s", e)
        finally:
            if engine is not None:
                engine.close()
            cam405.stop()

    threading.Thread(target=_loop, daemon=True, name="d405-loop").start()
    return engine is not None


def main():
    parser = argparse.ArgumentParser("Jabis Vision Pipeline")
    parser.add_argument("--server", default=f"ws://{_BACKEND_HOST}:9000/ws",
                        help="2호기 웹소켓 주소 (env: BACKEND_HOST 로 host override 가능)")
    parser.add_argument("--be-url", default="", help="BE 주소 (예: http://192.168.100.100:8000). 비워두면 BE push 비활성화")
    parser.add_argument("--fps", type=int, default=5, help="객체 감지 네트워크 전송 초당 횟수 (기본 5fps)")
    parser.add_argument("--cam-h", type=float, default=0.55, help="카메라 마운트 높이 m (기본 0.55)")
    parser.add_argument("--posture-interval", type=float, default=15.0, help="자세 데이터 전송 주기 초 (기본 15)")
    parser.add_argument("--display", action="store_true", help="카메라 화면 창 표시 (디스플레이 환경에서만 사용)")
    args = parser.parse_args()

    be_url = args.be_url.rstrip("/")
    if not be_url:
        logger.warning("--be-url 미설정: BE posture push 비활성화. FE 실시간 그래프 미동작.")

    # 0. BE frame upload worker 시작 (be_url 비어있으면 no-op)
    _start_frame_upload_worker(be_url)

    # 1. 네트워크 클라이언트 시작
    logger.info(f"서버({args.server}) 연결 준비 중...")
    client = JabisClient(uri=args.server)
    client.start()
    time.sleep(2)

    # 2. D405 PostureEngine 데몬 스레드 시작 (best-effort)
    posture_lock = threading.Lock()
    posture_store: list = [None, None]  # [0]=WS용, [1]=BE용
    posture_enabled = _start_posture_thread(posture_lock, posture_store, be_url)
    if not posture_enabled:
        logger.info("자세 전송 비활성화 상태로 계속합니다.")

    # 3. D456 비전 카메라 및 YOLO 디텍터 시작
    logger.info("D456 카메라 및 YOLO 초기화 중...")
    try:
        camera = RealsenseCamera(fps=30)
        camera.start()
    except Exception as e:
        logger.error(f"D456 카메라 시작 실패: {e}")
        return

    detector = YoloDetector(cam_h=args.cam_h)

    logger.info("비전 파이프라인 시작. 객체 인식 결과를 2호기로 전송합니다.")

    send_interval = 1.0 / args.fps
    last_send_time = time.time()
    last_posture_time = 0.0  # 즉시 첫 번째 posture 전송
    latest_detections: list = []

    if args.display:
        cv2.namedWindow("Jabis Vision Pipeline")

    try:
        while True:
            frame_data = camera.read()
            if frame_data is None:
                continue

            color_image, depth_colormap, depth_frame = frame_data

            # YOLO 감지
            detections = detector.detect(
                color_image,
                depth_frame=depth_frame,
                depth_intrinsics=camera.depth_intrinsics,
            )
            latest_detections = detections

            current_time = time.time()

            # 객체 감지 결과 전송 + Top 영상 업로드 (fps 제한)
            if current_time - last_send_time >= send_interval:
                if detections:
                    objects_data = [det.to_dict() for det in detections]
                    client.send_perception(objects_data)
                    logger.info(f"객체 전송 완료 (객체 수: {len(objects_data)})")
                # Top 영상 업로드 (객체 감지 여부와 무관)
                _enqueue_frame(_frame_upload_queue, "top", color_image)
                last_send_time = current_time

            # 자세 데이터 주기 전송 (posture_interval마다, 객체 감지 여부와 무관)
            if posture_enabled and current_time - last_posture_time >= args.posture_interval:
                with posture_lock:
                    ws_posture = posture_store[0]
                    be_posture = posture_store[1]

                # 2호기 WS: objects + posture (간략 스키마)
                objects_data = [det.to_dict() for det in latest_detections]
                client.send_full_perception(objects=objects_data, posture=ws_posture)
                status = ws_posture.get("main_status", "none") if ws_posture else "캘리브레이션 중"
                logger.info(f"자세 WS 전송 완료 (status={status}, 객체={len(objects_data)})")

                # BE REST: 상세 posture push (api_contract §8.1)
                if be_url and be_posture:
                    _push_posture_to_be(be_url, be_posture)
                    logger.info(f"자세 BE push 완료 (main_status={be_posture.get('main_status')})")

                last_posture_time = current_time

            # 디스플레이 모드
            if args.display:
                draw_detections(color_image, detections, color=(0, 255, 0))
                cv2.putText(color_image, f"Server: {args.server}", (10, 20),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
                tx_status = "SENDING" if detections else "NO DETECT"
                tx_color = (0, 255, 0) if detections else (0, 0, 255)
                cv2.putText(color_image, f"Status: {tx_status}", (10, 45),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, tx_color, 1)
                images = np.hstack((color_image, depth_colormap))
                cv2.imshow("Jabis Vision Pipeline", images)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    logger.info("종료 요청됨.")
                    break

    except KeyboardInterrupt:
        logger.info("종료 중... (Ctrl+C)")
    finally:
        camera.stop()
        if args.display:
            cv2.destroyAllWindows()
        logger.info("모든 자원이 해제되었습니다.")


if __name__ == "__main__":
    main()
