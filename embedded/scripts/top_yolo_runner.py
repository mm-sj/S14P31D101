"""1호기 Top 카메라 YOLO 실행기 — D456 프레임을 네트워크로 받아 YOLO 추론.

2호기에서 돌던 top_to_server.py 의 YOLO 부분을 1호기로 옮긴 버전. 2호기의 GPU
부담(Ollama + ACT) 을 줄이고 1호기의 idle GPU 를 활용.

데이터 흐름:
    2호기 camera_daemon  ─ ws://2호기:8001/camera/top ─→  1호기 NetworkCameraClient
        (D456 캡처 + JPEG 송출)                              ↓
                                                          YOLO 추론
                                                              ↓
                                                  ┌───────────┴───────────┐
                                                  ▼                       ▼
                                          2호기 server.py             BE /api/vision/upload/top
                                          (perception 결과)           (FE 영상)

환경변수:
    CAMERA_DAEMON_REMOTE_HOST  2호기 IP (default 192.168.100.230)
    CAMERA_DAEMON_REMOTE_PORT  2호기 WS 포트 (default 8001)
    BACKEND_HOST               BE 호스트 (default 192.168.10.2)

실행 (1호기):
    uv run python scripts/top_yolo_runner.py --be-url http://192.168.10.2:8000
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import cv2  # noqa: E402

_BACKEND_HOST = os.getenv("BACKEND_HOST", "192.168.10.2")
_REMOTE_HOST = os.getenv("CAMERA_DAEMON_REMOTE_HOST", "192.168.100.230")
_REMOTE_PORT = int(os.getenv("CAMERA_DAEMON_REMOTE_PORT", "8001"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("TopYoloRunner")

for _noisy in ("urllib3", "urllib3.connectionpool", "matplotlib",
               "matplotlib.font_manager", "asyncio", "websockets"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)

from network.client import JabisClient  # noqa: E402
from vision.be_uploader import enqueue_frame, start_upload_worker  # noqa: E402
from vision.network_camera_client import NetworkCameraClient, NetworkDepthClient  # noqa: E402
from vision.vision_detector import YoloDetector  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser("Jabis Top YOLO Runner (1호기)")
    parser.add_argument("--server", default=f"ws://{_REMOTE_HOST}:9000/ws",
                        help="2호기 server.py 웹소켓 주소 (perception 송신용)")
    parser.add_argument("--be-url", default="",
                        help="BE 주소 (예: http://192.168.10.2:8000)")
    parser.add_argument("--remote-host", default=_REMOTE_HOST,
                        help="2호기 IP (camera_daemon)")
    parser.add_argument("--remote-port", type=int, default=_REMOTE_PORT,
                        help="2호기 camera_daemon WS 포트")
    parser.add_argument("--fps", type=int, default=5,
                        help="객체 감지 송출 fps (기본 5)")
    parser.add_argument("--cam-h", type=float, default=0.55,
                        help="카메라 마운트 높이 (m). size3d.h 계산용.")
    args = parser.parse_args()

    be_url = args.be_url.rstrip("/")
    if not be_url:
        be_url = f"http://{_BACKEND_HOST}:8000"
        logger.info("--be-url 미설정, BACKEND_HOST 기반 fallback: %s", be_url)

    upload_q = start_upload_worker(be_url)

    logger.info("server.py(%s) 연결 준비 중...", args.server)
    client = JabisClient(uri=args.server)
    client.start()
    time.sleep(2)

    logger.info("2호기 camera_daemon (%s:%d) 연결 중...", args.remote_host, args.remote_port)
    camera = NetworkCameraClient(
        camera_id="top",
        host=args.remote_host,
        port=args.remote_port,
    )
    camera.start()

    depth_client = NetworkDepthClient(
        camera_id="top",
        host=args.remote_host,
        port=args.remote_port,
    )
    depth_client.start()

    detector = YoloDetector(cam_h=args.cam_h)
    logger.info("Top YOLO runner 시작 (1호기, depth WS 포함).")

    send_interval = 1.0 / max(1, args.fps)
    last_send_time = 0.0

    try:
        while True:
            # 새 프레임 도착까지 대기 (네트워크 cadence 와 자연 동기화 → CPU 폭주 방지)
            color_image = camera.read_new(timeout_s=1.0)
            if color_image is None:
                continue

            # color 와 최대한 동시 depth 읽기 (non-blocking)
            depth_frame = depth_client.read_new_depth(timeout_s=0.05)
            rs_intrinsics = depth_client.rs_intrinsics

            try:
                detections = detector.detect(
                    color_image,
                    depth_frame=depth_frame,
                    depth_intrinsics=rs_intrinsics,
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
                    det_summary = ", ".join(
                        f"{det.name}({det.confidence:.2f}"
                        + (f", z={det.position_3d['z']:.2f}m" if det.position_3d else "")
                        + ")"
                        for det in detections
                    )
                    logger.info("객체 전송 (객체 수: %d) [%s]", len(objects_data), det_summary)
                enqueue_frame(upload_q, "top", color_image)
                last_send_time = current_time
    except KeyboardInterrupt:
        logger.info("종료 중... (Ctrl+C)")
    finally:
        camera.stop()
        depth_client.stop()
        logger.info("Top YOLO runner 자원 해제 완료.")


if __name__ == "__main__":
    main()
