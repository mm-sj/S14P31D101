#!/usr/bin/env python
"""Publish RealSense color frames over ZMQ for LeRobot + local preview."""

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
import pyrealsense2 as rs
import zmq


logger = logging.getLogger(__name__)


def encode_image(image: np.ndarray, quality: int = 80) -> str:
    ok, buffer = cv2.imencode(".jpg", image, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    if not ok:
        raise RuntimeError("JPEG 인코딩 실패")
    return base64.b64encode(buffer).decode("utf-8")


def connected_realsense_serials() -> list[str]:
    context = rs.context()
    serials: list[str] = []
    for device in context.query_devices():
        with contextlib.suppress(Exception):
            serials.append(device.get_info(rs.camera_info.serial_number))
    return serials


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--serial",
        default="auto",
        help="RealSense serial number. 'auto'면 사용 가능한 장치를 SDK가 자동 선택합니다.",
    )
    parser.add_argument("--camera-name", default="front", help="ZMQ camera name key")
    parser.add_argument("--port", type=int, default=5555, help="ZMQ PUB port")
    parser.add_argument("--width", type=int, default=640)
    parser.add_argument("--height", type=int, default=480)
    parser.add_argument("--fps", type=int, default=15)
    parser.add_argument("--jpeg-quality", type=int, default=80)
    args = parser.parse_args()

    pipeline = rs.pipeline()
    config = rs.config()
    serial = args.serial.strip()
    serials = connected_realsense_serials()
    if serial.lower() not in {"", "auto"}:
        if serials and serial not in serials:
            raise RuntimeError(f"RealSense serial {serial} not found. connected={serials}")
        config.enable_device(serial)
    else:
        serial = "auto"
        if not serials:
            raise RuntimeError("No RealSense device connected")
        logger.info("RealSense auto mode. connected serials=%s", serials)
    # bgr8 keeps OpenCV/JPEG handling simple and matches current ZMQ image_server behavior.
    config.enable_stream(rs.stream.color, args.width, args.height, rs.format.bgr8, args.fps)

    context = zmq.Context()
    socket = context.socket(zmq.PUB)
    socket.setsockopt(zmq.SNDHWM, 20)
    socket.setsockopt(zmq.LINGER, 0)
    socket.bind(f"tcp://*:{args.port}")

    frame_times: deque[float] = deque(maxlen=60)

    logger.info(
        "Starting RealSense relay serial=%s camera=%s port=%s %sx%s@%s",
        serial,
        args.camera_name,
        args.port,
        args.width,
        args.height,
        args.fps,
    )

    try:
        profile = pipeline.start(config)
        with contextlib.suppress(Exception):
            selected_serial = profile.get_device().get_info(rs.camera_info.serial_number)
            logger.info("RealSense relay selected serial=%s", selected_serial)
        while True:
            t0 = time.time()
            frames = pipeline.wait_for_frames()
            color_frame = frames.get_color_frame()
            if not color_frame:
                continue

            image = np.asanyarray(color_frame.get_data())
            message = {
                "timestamps": {args.camera_name: time.time()},
                "images": {args.camera_name: encode_image(image, quality=args.jpeg_quality)},
            }

            with contextlib.suppress(zmq.Again):
                socket.send_string(json.dumps(message), zmq.NOBLOCK)

            frame_times.append(time.time() - t0)
            if len(frame_times) == frame_times.maxlen:
                logger.debug("relay fps %.1f", len(frame_times) / sum(frame_times))
    except KeyboardInterrupt:
        logger.info("Stopping RealSense relay")
    finally:
        with contextlib.suppress(Exception):
            pipeline.stop()
        socket.close()
        context.term()

    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    raise SystemExit(main())
