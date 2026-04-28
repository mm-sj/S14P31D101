#!/usr/bin/env python
"""Preview a LeRobot ZMQ camera stream with OpenCV."""

from __future__ import annotations

import argparse
import logging

import cv2

from lerobot.cameras.zmq import ZMQCamera, ZMQCameraConfig


logger = logging.getLogger(__name__)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--server-address", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5555)
    parser.add_argument("--camera-name", default="front")
    parser.add_argument("--window-name", default="LeRobot Preview")
    parser.add_argument("--width", type=int, default=640)
    parser.add_argument("--height", type=int, default=480)
    parser.add_argument("--warmup-s", type=int, default=1)
    parser.add_argument("--timeout-ms", type=int, default=5000)
    parser.add_argument("--display-width", type=int, default=1280)
    parser.add_argument("--display-height", type=int, default=720)
    args = parser.parse_args()

    camera = ZMQCamera(
        ZMQCameraConfig(
            server_address=args.server_address,
            port=args.port,
            camera_name=args.camera_name,
            width=args.width,
            height=args.height,
            warmup_s=args.warmup_s,
            timeout_ms=args.timeout_ms,
        )
    )

    # For preview, avoid failing during LeRobot's connect-time warmup. The
    # read loop below already waits for frames and gives slower ZMQ streams
    # more time to settle after PUB/SUB subscription startup.
    camera.connect(warmup=False)
    logger.info("Connected preview to %s:%s (%s)", args.server_address, args.port, args.camera_name)
    cv2.namedWindow(args.window_name, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(args.window_name, args.display_width, args.display_height)

    try:
        while True:
            frame = camera.read()
            cv2.imshow(args.window_name, frame)
            key = cv2.waitKey(1) & 0xFF
            if key in (27, ord("q")):
                break
    except KeyboardInterrupt:
        pass
    finally:
        camera.disconnect()
        cv2.destroyAllWindows()

    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    raise SystemExit(main())
