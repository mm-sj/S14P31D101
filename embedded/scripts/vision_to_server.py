"""카메라 ↔ 1호기(클라이언트) ↔ 2호기(서버) 실시간 비전 파이프라인.

D456으로 YOLO 객체 인식, D405로 자세 판정을 수행하고
결과를 2호기 서버로 실시간 전송합니다.

실행:
    # SSH 환경 (디스플레이 없음, 젯슨 프로덕션)
    uv run python scripts/vision_to_server.py

    # 디스플레이 있는 환경 (화면 확인 가능할 때)
    uv run python scripts/vision_to_server.py --display

    # 서버 IP를 직접 지정할 때
    uv run python scripts/vision_to_server.py --server ws://192.168.100.230:9000/ws

    # 카메라 높이·자세 전송 주기 조정
    uv run python scripts/vision_to_server.py --cam-h 0.53 --posture-interval 10
"""

from __future__ import annotations

import sys
from pathlib import Path

# scripts/ 안에서 실행해도 embedded/ 루트를 항상 찾을 수 있도록
sys.path.insert(0, str(Path(__file__).parent.parent))

import time
import argparse
import logging
import threading
import cv2

from vision.vision_camera import RealsenseCamera, draw_detections, np
from vision.vision_detector import YoloDetector
from network.client import JabisClient

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("VisionPipeline")


def _build_posture_dict(result) -> dict:
    """PostureResult → perception.posture 필드 dict 변환."""
    fo = result.forward_offset_metrics or {}
    return {
        "forward_offset_m": round(float(fo.get("forward_offset", 0.0)), 4),
        "neck_duration_min": 0,
        "status": result.main_status,
        "cva_deg": round(float(result.cva_mp_mean_deg or 0.0), 2),
    }


def _start_posture_thread(posture_lock: threading.Lock, posture_store: list) -> bool:
    """D405Camera + PostureEngine을 데몬 스레드로 시작.

    posture_store[0]에 최신 posture dict를 저장한다 (list를 mutable 컨테이너로 활용).
    D405 연결 실패 시 False 반환 (best-effort).
    """
    try:
        from vision.vision_D405_camera import D405Camera
        from vision.posture.engine import PostureEngine
    except ImportError as e:
        logger.warning("PostureEngine 임포트 실패, 자세 전송 비활성화: %s", e)
        return False

    try:
        cam405 = D405Camera()
        cam405.start()
    except Exception as e:
        logger.warning("D405 카메라 연결 실패, 자세 전송 비활성화: %s", e)
        return False

    engine = PostureEngine(cam405)
    engine.start_calibration(time.monotonic())
    logger.info("D405 PostureEngine 시작 (캘리브레이션 중...)")

    def _loop():
        try:
            while True:
                frame = cam405.read()
                if frame is None:
                    time.sleep(0.033)
                    continue
                result = engine.process(frame, time.monotonic())
                if result is not None:
                    with posture_lock:
                        posture_store[0] = _build_posture_dict(result)
        except Exception as e:
            logger.error("D405 posture loop 에러: %s", e)
        finally:
            engine.close()
            cam405.stop()

    threading.Thread(target=_loop, daemon=True, name="posture-d405").start()
    return True


def main():
    parser = argparse.ArgumentParser("Jabis Vision Pipeline")
    parser.add_argument("--server", default="ws://192.168.100.230:9000/ws", help="2호기 웹소켓 주소")
    parser.add_argument("--fps", type=int, default=5, help="객체 감지 네트워크 전송 초당 횟수 (기본 5fps)")
    parser.add_argument("--cam-h", type=float, default=0.55, help="카메라 마운트 높이 m (기본 0.55)")
    parser.add_argument("--posture-interval", type=float, default=15.0, help="자세 데이터 전송 주기 초 (기본 15)")
    parser.add_argument("--display", action="store_true", help="카메라 화면 창 표시 (디스플레이 환경에서만 사용)")
    args = parser.parse_args()

    # 1. 네트워크 클라이언트 시작
    logger.info(f"서버({args.server}) 연결 준비 중...")
    client = JabisClient(uri=args.server)
    client.start()
    time.sleep(2)

    # 2. D405 PostureEngine 데몬 스레드 시작 (best-effort)
    posture_lock = threading.Lock()
    posture_store: list[dict | None] = [None]  # posture_store[0] = 최신 posture dict
    posture_enabled = _start_posture_thread(posture_lock, posture_store)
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

            # 객체 감지 결과 전송 (fps 제한)
            if current_time - last_send_time >= send_interval:
                if detections:
                    objects_data = [det.to_dict() for det in detections]
                    client.send_perception(objects_data)
                    logger.info(f"객체 전송 완료 (객체 수: {len(objects_data)})")
                last_send_time = current_time

            # 자세 데이터 주기 전송 (posture_interval마다, 객체 감지 여부와 무관)
            if posture_enabled and current_time - last_posture_time >= args.posture_interval:
                with posture_lock:
                    posture_snap = posture_store[0]
                objects_data = [det.to_dict() for det in latest_detections]
                client.send_full_perception(objects=objects_data, posture=posture_snap)
                status = posture_snap.get("status", "none") if posture_snap else "캘리브레이션 중"
                logger.info(f"자세 전송 완료 (status={status}, 객체={len(objects_data)})")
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
