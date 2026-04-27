#!/usr/bin/env python
"""Publish OpenCV camera frames over ZMQ for LeRobot + local preview."""

from __future__ import annotations

import argparse
import base64
import contextlib
import json
import logging
import time
from collections import deque

import cv2
import numpy as np
import zmq


logger = logging.getLogger(__name__)


def encode_image(image: np.ndarray, quality: int = 80) -> str:
    ok, buffer = cv2.imencode(".jpg", image, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    if not ok:
        raise RuntimeError("JPEG 인코딩 실패")
    return base64.b64encode(buffer).decode("utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--device", default="/dev/video0", help="OpenCV device path or index")
    parser.add_argument("--camera-name", default="side", help="ZMQ camera name key")
    parser.add_argument("--port", type=int, default=5556, help="ZMQ PUB port")
    parser.add_argument("--width", type=int, default=640)
    parser.add_argument("--height", type=int, default=480)
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--jpeg-quality", type=int, default=80)
    parser.add_argument("--backend", type=int, default=200, help="OpenCV backend enum, default V4L2")
    parser.add_argument("--fourcc", default="MJPG", help="Camera FOURCC")
    parser.add_argument(
        "--startup-timeout-s",
        type=float,
        default=5.0,
        help="첫 프레임을 읽지 못하면 이 시간 뒤 실패로 종료",
    )
    args = parser.parse_args()

    index_or_path: int | str
    index_or_path = int(args.device) if str(args.device).isdigit() else args.device

    cap = cv2.VideoCapture(index_or_path, args.backend)
    if not cap.isOpened():
        raise RuntimeError(f"Failed to open OpenCV camera {args.device}")

    if args.fourcc:
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*args.fourcc))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, args.width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, args.height)
    cap.set(cv2.CAP_PROP_FPS, args.fps)

    logger.info(
        "OpenCV actual capture props: width=%s height=%s fps=%s fourcc=%s",
        int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
        int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
        cap.get(cv2.CAP_PROP_FPS),
        int(cap.get(cv2.CAP_PROP_FOURCC)),
    )

    context = zmq.Context()
    socket = context.socket(zmq.PUB)
    socket.setsockopt(zmq.SNDHWM, 20)
    socket.setsockopt(zmq.LINGER, 0)
    socket.bind(f"tcp://*:{args.port}")

    frame_times: deque[float] = deque(maxlen=60)

    logger.info(
        "Starting OpenCV relay device=%s camera=%s port=%s %sx%s@%s",
        args.device,
        args.camera_name,
        args.port,
        args.width,
        args.height,
        args.fps,
    )

    first_frame_deadline = time.monotonic() + args.startup_timeout_s
    read_failures = 0

    try:
        while True:
            t0 = time.time()
            ok, frame = cap.read()
            if not ok:
                read_failures += 1
                if time.monotonic() > first_frame_deadline:
                    raise RuntimeError(
                        f"OpenCV camera {args.device} opened but produced no frame "
                        f"within {args.startup_timeout_s:.1f}s "
                        f"(read_failures={read_failures})"
                    )
                continue
            first_frame_deadline = float("inf")

            message = {
                "timestamps": {args.camera_name: time.time()},
                "images": {args.camera_name: encode_image(frame, quality=args.jpeg_quality)},
            }

            with contextlib.suppress(zmq.Again):
                socket.send_string(json.dumps(message), zmq.NOBLOCK)

            frame_times.append(time.time() - t0)
            if len(frame_times) == frame_times.maxlen:
                logger.debug("relay fps %.1f", len(frame_times) / sum(frame_times))
    except KeyboardInterrupt:
        logger.info("Stopping OpenCV relay")
    finally:
        cap.release()
        socket.close()
        context.term()

    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    raise SystemExit(main())
