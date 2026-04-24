#!/usr/bin/env python3

from __future__ import annotations

import argparse
import time

from lerobot.motors import Motor, MotorNormMode
from lerobot.motors.feetech import FeetechMotorsBus, OperatingMode


def make_bus(port: str) -> FeetechMotorsBus:
    return FeetechMotorsBus(
        port=port,
        motors={
            "shoulder_pan": Motor(1, "sts3215", MotorNormMode.DEGREES),
            "shoulder_lift": Motor(2, "sts3215", MotorNormMode.DEGREES),
            "elbow_flex": Motor(3, "sts3215", MotorNormMode.DEGREES),
            "wrist_flex": Motor(4, "sts3215", MotorNormMode.DEGREES),
            "wrist_roll": Motor(5, "sts3215", MotorNormMode.DEGREES),
            "gripper": Motor(6, "sts3215", MotorNormMode.RANGE_0_100),
        },
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", required=True)
    parser.add_argument("--label", default="arm")
    parser.add_argument("--raw-delta", type=int, default=80)
    parser.add_argument("--dwell-s", type=float, default=0.4)
    args = parser.parse_args()

    bus = make_bus(args.port)
    print(f"[motion] {args.label}: {args.port}")
    approx_deg = args.raw_delta * 360.0 / 4095.0
    print(f"[motion] shoulder_pan raw delta={args.raw_delta} (대략 ±{approx_deg:.1f}도)")
    bus.connect()
    try:
        bus.write("Operating_Mode", "shoulder_pan", OperatingMode.POSITION.value, normalize=False, num_retry=1)
        bus.enable_torque("shoulder_pan", num_retry=1)

        current = int(bus.read("Present_Position", "shoulder_pan", normalize=False, num_retry=1))
        model = bus.motors["shoulder_pan"].model
        max_res = bus.model_resolution_table[model] - 1
        lower = max(0, current - args.raw_delta)
        upper = min(max_res, current + args.raw_delta)

        for target in (upper, lower, current):
            bus.write("Goal_Position", "shoulder_pan", target, normalize=False, num_retry=1)
            time.sleep(args.dwell_s)
    finally:
        if bus.is_connected:
            try:
                bus.disable_torque("shoulder_pan", num_retry=1)
            except Exception:
                pass
            bus.disconnect(disable_torque=False)

    print(f"[motion] {args.label}: 완료")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
