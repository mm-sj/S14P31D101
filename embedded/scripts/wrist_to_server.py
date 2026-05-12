"""2호기 손목 카메라(좌/우) → BE MJPEG 스트림 sender.

camera_daemon 이 V4L2 디바이스를 점유하고 /dev/shm/camera_arm-left 와
/dev/shm/camera_arm-right 에 raw 프레임을 기록하면, 이 sender 가 SHM 에서
읽어 BE 의 /api/vision/upload/{arm-left|arm-right} 로 5fps 업로드한다.

기존 V4L2 직접 점유 (cv2.VideoCapture) 방식이 baton-pass 패턴에 의존했지만,
camera_daemon 이 카메라를 항상 점유하므로 SIGTERM 인계가 불필요해짐.

환경변수:
    BACKEND_HOST       BE 호스트 (default 127.0.0.1)
    MOCK_LEFT_ARM_CAM  "true" 면 좌 wrist capture 스킵
    MOCK_RIGHT_ARM_CAM "true" 면 우 wrist capture 스킵

실행 (2호기):
    uv run python scripts/wrist_to_server.py --be-url http://127.0.0.1:8000
"""
from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from vision.be_uploader import enqueue_frame, start_upload_worker  # noqa: E402
from vision.camera_client import CameraClient  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("WristSender")

UPLOAD_INTERVAL_S = 0.2  # 5fps 업로드 cadence


def _shm_capture_loop(
    camera_id: str,
    upload_q,
    stop_event: threading.Event,
) -> None:
    """SHM 에서 새 프레임 받아 BE 업로드 큐로 enqueue.

    camera_daemon 이 띄워져 있고 /dev/shm/camera_<id> 가 존재해야 함.
    """
    client = CameraClient(camera_id=camera_id)
    try:
        client.start()
    except Exception as e:
        logger.error("[%s] CameraClient 시작 실패: %s — capture 종료", camera_id, e)
        return

    logger.info("[%s] capture 시작 (upload=5fps from SHM)", camera_id)
    last_upload = 0.0
    try:
        while not stop_event.is_set():
            # 새 프레임 도착까지 대기 (cadence 자동 동기화 → CPU 폭주 방지)
            frame = client.read_new(timeout_s=1.0)
            if frame is None:
                continue
            now = time.monotonic()
            if now - last_upload >= UPLOAD_INTERVAL_S:
                enqueue_frame(upload_q, camera_id, frame)
                last_upload = now
    except Exception:
        logger.exception("[%s] capture 루프 에러", camera_id)
    finally:
        client.stop()
        logger.info("[%s] capture 종료", camera_id)


def main() -> int:
    parser = argparse.ArgumentParser("Jabis Wrist Camera Sender (SHM-based)")
    parser.add_argument(
        "--be-url",
        default="",
        help="BE 주소 (예: http://127.0.0.1:8000). 비우면 BACKEND_HOST 환경변수에서 fallback.",
    )
    args = parser.parse_args()

    be_url = args.be_url.rstrip("/")
    if not be_url:
        host = os.getenv("BACKEND_HOST", "").strip()
        if host:
            be_url = f"http://{host}:8000"
    if not be_url:
        logger.error("--be-url 또는 BACKEND_HOST 필수. 종료.")
        return 1

    mock_left = os.getenv("MOCK_LEFT_ARM_CAM", "false").lower() == "true"
    mock_right = os.getenv("MOCK_RIGHT_ARM_CAM", "false").lower() == "true"

    if mock_left and mock_right:
        logger.info("MOCK_LEFT_ARM_CAM + MOCK_RIGHT_ARM_CAM 모두 true — sender 종료")
        return 0

    # 종료 신호 — camera_daemon 의 baton-pass 불필요해졌으므로 단순 정리만.
    stop_event = threading.Event()

    def _on_signal(signum, _frame):
        logger.info("종료 신호 수신 (signal=%d)", signum)
        stop_event.set()

    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)

    upload_q = start_upload_worker(be_url)
    if upload_q is None:
        logger.error("upload worker 시작 실패 (be_url=%s)", be_url)
        return 1

    started = []
    if not mock_left:
        t = threading.Thread(
            target=_shm_capture_loop,
            args=("arm-left", upload_q, stop_event),
            daemon=True,
            name="wrist-l-capture",
        )
        t.start()
        started.append(t)
    else:
        logger.info("MOCK_LEFT_ARM_CAM=true — 좌 wrist capture 스킵")

    if not mock_right:
        t = threading.Thread(
            target=_shm_capture_loop,
            args=("arm-right", upload_q, stop_event),
            daemon=True,
            name="wrist-r-capture",
        )
        t.start()
        started.append(t)
    else:
        logger.info("MOCK_RIGHT_ARM_CAM=true — 우 wrist capture 스킵")

    if not started:
        logger.warning("capture 스레드가 하나도 시작되지 않음 — 종료")
        return 0

    while not stop_event.wait(0.5):
        pass

    for t in started:
        t.join(timeout=2.0)
    logger.info("wrist sender 종료 완료")
    return 0


if __name__ == "__main__":
    sys.exit(main())
