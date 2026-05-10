"""2호기 손목 카메라(좌/우) → BE MJPEG 스트림 sender.

UVC 웹캠 (cv2.VideoCapture, V4L2) 으로 잡힌 wrist 카메라 프레임을
BE의 POST /api/vision/upload/{camera_id} (camera_id ∈ {arm-left, arm-right})
로 5fps 업로드해 FE 대시보드의 손목 카메라 슬롯을 채운다.

환경변수:
- BACKEND_HOST: BE 호스트 (default: 127.0.0.1) — `--be-url` 미지정 시 fallback
- HOST_WRIST_LEFT_DEVICE / HOST_WRIST_RIGHT_DEVICE: by-path device 경로
  (host.local.env 패턴; embedded/config/lerobot/host.local.env 참조)
- MOCK_LEFT_ARM_CAM / MOCK_RIGHT_ARM_CAM: "true" 면 해당 wrist capture 스킵
- WRIST_CAPTURE_FPS: capture fps (default: 30; upload 는 5fps 별도 제한)
- WRIST_FOURCC: V4L2 fourcc (default: MJPG)

설계: BE upload 는 vision/be_uploader.py 의 공통 worker(드롭-라테스트 큐) 사용.
좌/우 캡처는 각각 별도 데몬 스레드. SIGTERM/SIGINT 수신 시 stop_event 로
모든 capture loop 가 cap.release() 후 정상 종료 — lerobot 으로 카메라
점유권을 넘기는 배턴 터치 패턴(32_run_policy.sh)에서 호출됨.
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

# scripts/ 안에서 실행해도 embedded/ 루트를 항상 찾을 수 있도록
sys.path.insert(0, str(Path(__file__).parent.parent))

import cv2

from vision.be_uploader import enqueue_frame, start_upload_worker

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("WristSender")


def _camera_capture_loop(
    camera_id: str,
    device_path: str,
    camera_index: int,
    capture_fps: int,
    fourcc: str,
    upload_q,
    upload_interval: float,
    stop_event: threading.Event,
) -> None:
    """단일 wrist 카메라 capture + 5fps upload enqueue 데몬 루프.

    device_path 우선, 비어있으면 camera_index (정수) fallback.
    stop_event 가 set 되면 cap.release() 후 정상 종료.
    """
    if device_path:
        cap_repr = device_path
    elif camera_index >= 0:
        cap_repr = f"index={camera_index}"
    else:
        logger.warning("%s: device 경로/인덱스 모두 미설정 — capture 스킵", camera_id)
        return

    # LeRobot이 카메라를 막 해제한 직후 재시작하는 경우 device가 아직 busy일 수 있음.
    # 최대 5초간 0.5초 간격으로 재시도.
    cap = None
    for attempt in range(10):
        if stop_event.is_set():
            return
        if device_path:
            cap = cv2.VideoCapture(device_path, cv2.CAP_V4L2)
        else:
            cap = cv2.VideoCapture(camera_index)
        if cap.isOpened():
            break
        cap.release()
        cap = None
        if attempt == 0:
            logger.warning("%s: cv2.VideoCapture(%s) 열기 실패 — 재시도 중", camera_id, cap_repr)
        stop_event.wait(0.5)
    if cap is None or not cap.isOpened():
        logger.error("%s: cv2.VideoCapture(%s) 5초 내 열기 실패 — capture 포기", camera_id, cap_repr)
        if cap:
            cap.release()
        return

    try:
        if fourcc:
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*fourcc))
        if capture_fps:
            cap.set(cv2.CAP_PROP_FPS, float(capture_fps))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

        logger.info(
            "%s: capture 시작 (%s, fps=%d, fourcc=%s, upload=5fps)",
            camera_id, cap_repr, capture_fps, fourcc,
        )

        last_upload = 0.0
        while not stop_event.is_set():
            ret, frame = cap.read()
            if not ret:
                if stop_event.wait(0.05):
                    break
                continue
            now = time.monotonic()
            if now - last_upload >= upload_interval:
                enqueue_frame(upload_q, camera_id, frame)
                last_upload = now
    except Exception as e:
        logger.error("%s: capture 루프 에러: %s", camera_id, e)
    finally:
        cap.release()
        logger.info("%s: capture 종료 (cap.release 완료)", camera_id)


def main() -> int:
    parser = argparse.ArgumentParser("Jabis Wrist Camera Sender")
    parser.add_argument(
        "--be-url",
        default="",
        help="BE 주소 (예: http://192.168.100.230:8000). 비우면 BACKEND_HOST 환경변수에서 host 만 fallback.",
    )
    parser.add_argument(
        "--left-device",
        default=os.getenv("HOST_WRIST_LEFT_DEVICE", ""),
        help="좌 wrist UVC by-path device (default: env HOST_WRIST_LEFT_DEVICE)",
    )
    parser.add_argument(
        "--right-device",
        default=os.getenv("HOST_WRIST_RIGHT_DEVICE", ""),
        help="우 wrist UVC by-path device (default: env HOST_WRIST_RIGHT_DEVICE)",
    )
    parser.add_argument(
        "--left-index",
        type=int,
        default=int(os.getenv("HOST_WRIST_LEFT_INDEX", "0")),
        help="좌 wrist 정수 인덱스 (--left-device 비어있을 때 fallback, default 0)",
    )
    parser.add_argument(
        "--right-index",
        type=int,
        default=int(os.getenv("HOST_WRIST_RIGHT_INDEX", "1")),
        help="우 wrist 정수 인덱스 (--right-device 비어있을 때 fallback, default 1)",
    )
    parser.add_argument(
        "--capture-fps",
        type=int,
        default=int(os.getenv("WRIST_CAPTURE_FPS", "30")),
        help="capture fps (upload 는 5fps 별도)",
    )
    parser.add_argument(
        "--fourcc",
        default=os.getenv("WRIST_FOURCC", "MJPG"),
        help="V4L2 fourcc (default: MJPG)",
    )
    args = parser.parse_args()

    # be_url 정리: 비어있으면 BACKEND_HOST 에서 host 만 받아 http://host:8000 형태로 보강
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

    # 종료 신호 핸들러 — lerobot 진입 시 32_run_policy.sh 가 SIGTERM 송신
    stop_event = threading.Event()

    def _on_signal(signum, _frame):
        logger.info("종료 신호 수신 (signal=%d) — capture release 후 종료", signum)
        stop_event.set()

    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)

    # upload worker (좌/우 공용; vision/be_uploader 가 프로세스 글로벌 1개 보장)
    upload_q = start_upload_worker(be_url)
    if upload_q is None:
        logger.error("upload worker 시작 실패 (be_url=%s)", be_url)
        return 1

    upload_interval = 0.2  # 5fps

    started = []
    if not mock_left:
        t = threading.Thread(
            target=_camera_capture_loop,
            args=("arm-left", args.left_device, args.left_index, args.capture_fps,
                  args.fourcc, upload_q, upload_interval, stop_event),
            daemon=True,
            name="wrist-l-capture",
        )
        t.start()
        started.append(t)
    else:
        logger.info("MOCK_LEFT_ARM_CAM=true — 좌 wrist capture 스킵")

    if not mock_right:
        t = threading.Thread(
            target=_camera_capture_loop,
            args=("arm-right", args.right_device, args.right_index, args.capture_fps,
                  args.fourcc, upload_q, upload_interval, stop_event),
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

    # 메인 스레드는 stop_event 까지 대기
    while not stop_event.wait(0.5):
        pass

    # capture 스레드 정리 시간
    for t in started:
        t.join(timeout=2.0)
    logger.info("wrist sender 종료 완료")
    return 0


if __name__ == "__main__":
    sys.exit(main())
