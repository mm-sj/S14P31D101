#!/usr/bin/env python3

from __future__ import annotations

import argparse

from force_move_motor import main as force_move_main


def main() -> int:
    parser = argparse.ArgumentParser(
        description="호환용 래퍼: gripper(id=6)에 대해 force_move_motor.py 를 실행합니다."
    )
    parser.add_argument("--port", required=True, help="예: /dev/so101_left")
    parser.add_argument("--max-delta", type=int, default=1500)
    parser.add_argument("--step", type=int, default=50)
    parser.add_argument("--dwell-s", type=float, default=0.3)
    parser.add_argument("--direction", choices=["up", "down", "auto"], default="auto")
    parser.add_argument("--load-limit", type=int, default=40)
    args = parser.parse_args()

    argv = [
        "--port",
        args.port,
        "--motor",
        "gripper",
        "--max-delta",
        str(args.max_delta),
        "--step",
        str(args.step),
        "--dwell-s",
        str(args.dwell_s),
        "--direction",
        args.direction,
        "--load-limit",
        str(args.load_limit),
    ]
    return force_move_main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
