#!/usr/bin/env python3

from __future__ import annotations

import argparse
import time

from lerobot.motors import Motor, MotorNormMode
from lerobot.motors.feetech import FeetechMotorsBus


MOTOR_ORDER = [
    "shoulder_pan",
    "shoulder_lift",
    "elbow_flex",
    "wrist_flex",
    "wrist_roll",
    "gripper",
]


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


def clear_screen() -> None:
    print("\x1b[2J\x1b[H", end="")


def print_table(bus: FeetechMotorsBus, target: int, tolerance: int) -> None:
    positions = bus.sync_read("Present_Position", MOTOR_ORDER, normalize=False)

    print(f"target={target}  tolerance=+/-{tolerance}  encoder_range=0..4095")
    print()
    print(f"{'motor':<16} {'id':>2} {'raw':>6} {'delta':>7} {'status':>6}")

    for motor in MOTOR_ORDER:
        raw = int(positions[motor])
        delta = raw - target
        status = "OK" if abs(delta) <= tolerance else "ADJUST"
        print(f"{motor:<16} {bus.motors[motor].id:>2} {raw:>6} {delta:>+7} {status:>6}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="STS3215 raw encoder 값을 읽어 목표값과 차이를 확인합니다."
    )
    parser.add_argument("--port", required=True, help="예: /dev/so101_left")
    parser.add_argument(
        "--target",
        type=int,
        default=2047,
        help="목표 raw encoder 값. STS3215 정중앙은 보통 2047입니다.",
    )
    parser.add_argument(
        "--tolerance",
        type=int,
        default=20,
        help="허용 오차 raw 값. 기본값은 +/-20 입니다.",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="연속 갱신 모드로 표시합니다. 손으로 맞출 때 유용합니다.",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=0.2,
        help="watch 모드 갱신 주기(초). 기본값은 0.2 입니다.",
    )
    parser.add_argument(
        "--disable-torque",
        action="store_true",
        help="시작 시 전체 모터 토크를 내려 손으로 움직이기 쉽게 합니다.",
    )
    args = parser.parse_args()

    if not 0 <= args.target <= 4095:
        raise SystemExit("--target must be between 0 and 4095")
    if args.tolerance < 0:
        raise SystemExit("--tolerance must be >= 0")
    if args.interval <= 0:
        raise SystemExit("--interval must be > 0")

    bus = make_bus(args.port)
    bus.connect()

    try:
        if args.disable_torque:
            bus.disable_torque()

        if not args.watch:
            print_table(bus, args.target, args.tolerance)
            return 0

        while True:
            clear_screen()
            print_table(bus, args.target, args.tolerance)
            print()
            print("Ctrl+C 로 종료")
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print()
        print("종료합니다.")
        return 0
    finally:
        if bus.is_connected:
            bus.disconnect(disable_torque=False)


if __name__ == "__main__":
    raise SystemExit(main())
