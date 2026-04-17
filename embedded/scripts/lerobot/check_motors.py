#!/usr/bin/env python3

from __future__ import annotations

import argparse
from dataclasses import dataclass

from lerobot.motors import Motor, MotorNormMode
from lerobot.motors.feetech import FeetechMotorsBus


@dataclass
class ArmPorts:
    robot_port: str
    teleop_port: str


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


def check_arm(label: str, port: str) -> int:
    print(f"[{label}] {port}")
    bus = make_bus(port)
    try:
        bus.connect()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc}")
        return 1
    else:
        print("OK: motor ids 1~6 응답 확인")
        return 0
    finally:
        if bus.is_connected:
            bus.disconnect(disable_torque=False)
        print()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--robot-port", required=True)
    parser.add_argument("--teleop-port", required=True)
    args = parser.parse_args()

    failures = 0
    failures += check_arm("follower/robot", args.robot_port)
    failures += check_arm("leader/teleop", args.teleop_port)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
