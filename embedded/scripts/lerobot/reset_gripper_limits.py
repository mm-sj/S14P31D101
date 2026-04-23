#!/usr/bin/env python3

from __future__ import annotations

import argparse

from lerobot.motors import Motor, MotorNormMode
from lerobot.motors.feetech import FeetechMotorsBus


def main() -> int:
    parser = argparse.ArgumentParser(
        description="그리퍼 모터의 Min/Max Position Limit을 0..4095 풀 레인지로 리셋합니다."
    )
    parser.add_argument("--port", required=True, help="예: /dev/ttyACM0")
    parser.add_argument("--motor", default="gripper")
    parser.add_argument("--id", type=int, default=6)
    parser.add_argument("--apply", action="store_true",
                        help="실제로 EEPROM에 씁니다. 기본은 read-only.")
    args = parser.parse_args()

    bus = FeetechMotorsBus(
        port=args.port,
        motors={args.motor: Motor(args.id, "sts3215", MotorNormMode.RANGE_0_100)},
    )
    bus.connect()
    try:
        for reg in ["Min_Position_Limit", "Max_Position_Limit", "Present_Position", "Homing_Offset"]:
            try:
                v = int(bus.read(reg, args.motor, normalize=False, num_retry=1))
                print(f"  [before] {reg:25} = {v}")
            except Exception as exc:
                print(f"  [before] {reg:25} = ERR ({exc})")

        if not args.apply:
            print()
            print("[dry-run] 실제 변경하려면 --apply 추가")
            return 0

        print()
        print("[apply] Min_Position_Limit = 0, Max_Position_Limit = 4095 로 EEPROM 기록...")
        bus.write("Min_Position_Limit", args.motor, 0, normalize=False, num_retry=2)
        bus.write("Max_Position_Limit", args.motor, 4095, normalize=False, num_retry=2)

        print()
        for reg in ["Min_Position_Limit", "Max_Position_Limit"]:
            v = int(bus.read(reg, args.motor, normalize=False, num_retry=1))
            print(f"  [after]  {reg:25} = {v}")

        print()
        print("[done] 이제 force_open_gripper.py 다시 시도하세요.")
    finally:
        if bus.is_connected:
            bus.disconnect(disable_torque=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
