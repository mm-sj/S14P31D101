"""2호기 Top 카메라(D456) → BE MJPEG + YOLO 객체 인식 → server.py WebSocket sender.

D456 RealSense로 Top-down 영상을 캡처하고:
- BE POST /api/vision/upload/top  — FE 대시보드 Top 슬롯
- YOLO 객체 인식 결과 → 2호기 server.py WebSocket (perception.objects)

환경변수:
- BACKEND_HOST: BE/WS 호스트 (default: 127.0.0.1, 2호기 로컬)
- MOCK_TOP_CAM: "true" 이면 즉시 종료 (no-op)
- D456_SERIAL: RealSense D456 시리얼 번호 (default: 248622302354)

실행 (2호기):
    uv run python scripts/top_to_server.py --be-url http://127.0.0.1:8000
"""

from __future__ import annotations

import os
import signal
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import time
import argparse
import logging

_BACKEND_HOST = os.getenv("BACKEND_HOST", "127.0.0.1")

import cv2

from vision.vision_camera import RealsenseCamera, draw_detections
import numpy as np
from vision.vision_detector import YoloDetector

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("TopSender")

for _noisy in ("urllib3", "urllib3.connectionpool", "matplotlib",
               "matplotlib.font_manager", "asyncio", "websockets"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)

from network.client import JabisClient
from vision.be_uploader import start_upload_worker, enqueue_frame

_frame_upload_queue = None


def main():
    parser = argparse.ArgumentParser("Jabis Top Camera Sender (2호기 D456)")
    parser.add_argument("--server", default=f"ws://{_BACKEND_HOST}:9000/ws",
                        help="2호기 server.py 웹소켓 주소")
    parser.add_argument("--be-url", default="",
                        help="BE 주소 (예: http://127.0.0.1:8000)")
    parser.add_argument("--fps", type=int, default=5, help="객체 감지 전송 fps (기본 5)")
    parser.add_argument("--cam-h", type=float, default=0.55, help="카메라 마운트 높이 m (기본 0.55)")
    parser.add_argument("--display", action="store_true", help="디스플레이 환경에서만 사용")
    args = parser.parse_args()

    if os.getenv("MOCK_TOP_CAM", "false").lower() == "true":
        logger.info("MOCK_TOP_CAM=true — top_to_server 종료 (no-op)")
        return

    # 32_run_policy.sh 의 baton-pass(SIGTERM 인계) 받으면 finally 블록까지
    # 도달하도록 KeyboardInterrupt 로 변환. D456 release 보장 안 되면 lerobot
    # 이 EBUSY 로 fail.
    def _on_signal(signum, _frame):  # noqa: ARG001
        logger.info("종료 신호 수신 (signal=%d) — D456 release 후 종료", signum)
        raise KeyboardInterrupt()

    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)

    be_url = args.be_url.rstrip("/")
    if not be_url:
        host = _BACKEND_HOST
        be_url = f"http://{host}:8000"
        logger.info(f"--be-url 미설정, BACKEND_HOST 기반 fallback: {be_url}")

    global _frame_upload_queue
    _frame_upload_queue = start_upload_worker(be_url)

    logger.info(f"server.py({args.server}) 연결 준비 중...")
    client = JabisClient(uri=args.server)
    client.start()
    time.sleep(2)

    logger.info("D456 카메라 및 YOLO 초기화 중...")
    try:
        camera = RealsenseCamera(fps=30)
        camera.start()
    except Exception as e:
        logger.error(f"D456 카메라 시작 실패: {e}")
        return

    detector = YoloDetector(cam_h=args.cam_h)
    logger.info("Top 카메라 파이프라인 시작. 객체 인식 결과를 server.py로 전송합니다.")

    send_interval = 1.0 / args.fps
    last_send_time = time.time()

    if args.display:
        cv2.namedWindow("Jabis Top Camera")

    try:
        while True:
            frame_data = camera.read()
            if frame_data is None:
                continue

            color_image, depth_colormap, depth_frame = frame_data

            try:
                detections = detector.detect(
                    color_image,
                    depth_frame=depth_frame,
                    depth_intrinsics=camera.depth_intrinsics,
                )
            except Exception as e:
                if not getattr(main, "_yolo_warned", False):
                    logger.warning("YOLO 추론 실패 (raw 영상 업로드는 계속): %s", e)
                    main._yolo_warned = True
                detections = []

            current_time = time.time()
            if current_time - last_send_time >= send_interval:
                if detections:
                    objects_data = [det.to_dict() for det in detections]
                    client.send_perception(objects_data)
                    logger.info(f"객체 전송 완료 (객체 수: {len(objects_data)})")
                enqueue_frame(_frame_upload_queue, "top", color_image)
                last_send_time = current_time

            if args.display:
                draw_detections(color_image, detections, color=(0, 255, 0))
                tx_status = "SENDING" if detections else "NO DETECT"
                tx_color = (0, 255, 0) if detections else (0, 0, 255)
                cv2.putText(color_image, f"Status: {tx_status}", (10, 30),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.7, tx_color, 2)
                images = np.hstack((color_image, depth_colormap))
                cv2.imshow("Jabis Top Camera", images)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break

    except KeyboardInterrupt:
        logger.info("종료 중... (Ctrl+C)")
    finally:
        camera.stop()
        if args.display:
            cv2.destroyAllWindows()
        logger.info("Top 카메라 자원 해제 완료.")


if __name__ == "__main__":
    main()
