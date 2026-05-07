"""BE `/api/vision/upload/{camera_id}` 공통 frame upload 헬퍼.

캡처 루프(YOLO/posture/lerobot 등)가 BE 응답을 기다리지 않도록, drop-latest
큐(maxsize=1) + 데몬 worker thread 1개로 분리. 같은 프로세스 안에서 여러
카메라가 같은 큐를 공유하며, BE 다운/지연시에도 캡처 측엔 무영향.

사용:
    from vision.be_uploader import start_upload_worker, enqueue_frame

    q = start_upload_worker(be_url)  # 한 번만 호출
    enqueue_frame(q, "top",   frame_bgr)   # 5fps throttle 은 호출처 책임
    enqueue_frame(q, "front", frame_bgr)
"""

from __future__ import annotations

import logging
import queue
import threading

import cv2
import requests

logger = logging.getLogger(__name__)

_upload_queue: queue.Queue | None = None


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


def _worker_loop(be_url: str, q: queue.Queue) -> None:
    """큐에서 (camera_id, jpeg_bytes) 받아 BE에 POST. 데몬 스레드 본체."""
    while True:
        camera_id, jpeg_bytes = q.get()
        _upload_frame_to_be(be_url, camera_id, jpeg_bytes)


def start_upload_worker(be_url: str, queue_size: int = 1) -> queue.Queue | None:
    """프로세스 내 BE frame upload worker thread 를 1회 시작하고 큐 반환.

    drop-latest 큐(maxsize=queue_size, default 1) 사용 — 가득 차면 옛 frame 버림.
    be_url 비어있으면 None 반환 (호출처에서 enqueue_frame 도 no-op 처리됨).
    이미 시작된 worker 가 있으면 기존 큐 반환 (중복 방지).
    """
    global _upload_queue
    if not be_url:
        return None
    if _upload_queue is not None:
        return _upload_queue
    _upload_queue = queue.Queue(maxsize=queue_size)
    threading.Thread(
        target=_worker_loop,
        args=(be_url, _upload_queue),
        daemon=True,
        name="be-frame-upload-worker",
    ).start()
    logger.info("BE frame upload worker 시작 (be_url=%s)", be_url)
    return _upload_queue


def enqueue_frame(q: queue.Queue | None, camera_id: str, frame_bgr,
                  jpeg_quality: int = 80) -> None:
    """frame_bgr 를 JPEG(quality=jpeg_quality) 로 인코딩해 큐에 put. drop-latest."""
    if q is None or frame_bgr is None:
        return
    try:
        ok, jpeg = cv2.imencode(
            ".jpg", frame_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), int(jpeg_quality)]
        )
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
