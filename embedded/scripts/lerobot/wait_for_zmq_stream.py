#!/usr/bin/env python
"""Wait until a ZMQ camera stream publishes at least one frame."""

from __future__ import annotations

import argparse
import json
import time

import zmq


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--server-address", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--camera-name", required=True)
    parser.add_argument("--timeout-s", type=float, default=8.0)
    args = parser.parse_args()

    deadline = time.monotonic() + args.timeout_s

    context = zmq.Context()
    socket = context.socket(zmq.SUB)
    socket.setsockopt_string(zmq.SUBSCRIBE, "")
    socket.setsockopt(zmq.CONFLATE, True)
    socket.setsockopt(zmq.RCVTIMEO, 250)
    socket.connect(f"tcp://{args.server_address}:{args.port}")

    try:
        while time.monotonic() < deadline:
            try:
                message = socket.recv_string()
            except zmq.Again:
                continue

            payload = json.loads(message)
            images = payload.get("images", {})
            if args.camera_name in images:
                print(
                    f"[ready] ZMQ stream {args.camera_name}@{args.server_address}:{args.port} first frame received"
                )
                return 0

        print(
            f"[error] ZMQ stream {args.camera_name}@{args.server_address}:{args.port} "
            f"first frame timeout after {args.timeout_s:.1f}s"
        )
        return 1
    finally:
        socket.close()
        context.term()


if __name__ == "__main__":
    raise SystemExit(main())
