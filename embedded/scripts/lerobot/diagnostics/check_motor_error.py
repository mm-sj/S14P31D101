#!/usr/bin/env python3

from __future__ import annotations

import argparse

from lerobot.motors import Motor, MotorNormMode
from lerobot.motors.feetech import FeetechMotorsBus


MOTOR_ID_BY_NAME = {
    "shoulder_pan": 1,
    "shoulder_lift": 2,
    "elbow_flex": 3,
    "wrist_flex": 4,
    "wrist_roll": 5,
    "gripper": 6,
}


HARDWARE_ERROR_BITS = {
    0x01: "Voltage 에러 (전압 범위 벗어남)",
    0x04: "Overheating (온도 초과)",
    0x08: "Angle limit 에러",
    0x20: "Overload (스톨/과부하 보호 latch)",
    0x80: "기타 하드웨어 에러",
}


def decode_hw_error(value: int) -> list[str]:
    if value == 0:
        return []
    return [msg for bit, msg in HARDWARE_ERROR_BITS.items() if value & bit]


def main() -> int:
    parser = argparse.ArgumentParser(description="Feetech STS3215 단일 모터 상태/에러 진단")
    parser.add_argument("--port", required=True, help="예: /dev/so101_left")
    parser.add_argument(
        "--motor",
        default="gripper",
        choices=list(MOTOR_ID_BY_NAME.keys()),
        help="진단할 모터 이름 (기본: gripper)",
    )
    parser.add_argument(
        "--id",
        type=int,
        default=None,
        help="모터 ID 직접 지정 (지정 시 --motor 보다 우선)",
    )
    args = parser.parse_args()

    motor_id = args.id if args.id is not None else MOTOR_ID_BY_NAME[args.motor]
    norm = MotorNormMode.RANGE_0_100 if args.motor == "gripper" else MotorNormMode.DEGREES

    bus = FeetechMotorsBus(
        port=args.port,
        motors={args.motor: Motor(motor_id, "sts3215", norm)},
    )

    print(f"[diag] port={args.port} motor={args.motor} id={motor_id}")
    print()

    bus.connect()
    try:
        regs = [
            "Present_Position",
            "Present_Load",
            "Present_Voltage",
            "Present_Temperature",
            "Hardware_Error_Status",
            "Moving",
            "Torque_Enable",
            "Operating_Mode",
            "Goal_Position",
            "Torque_Limit",
            "Max_Torque_Limit",
        ]
        values: dict[str, int | None] = {}
        for reg in regs:
            try:
                values[reg] = int(bus.read(reg, args.motor, normalize=False, num_retry=1))
            except Exception as exc:
                values[reg] = None
                print(f"  {reg:25} = ERR ({exc})")
                continue
            print(f"  {reg:25} = {values[reg]}")

        print()
        print("=" * 60)
        print("진단 해석")
        print("=" * 60)

        hw = values.get("Hardware_Error_Status")
        if hw is None:
            print("  [!] Hardware_Error_Status 읽기 실패. 통신 불안정 가능.")
        elif hw == 0:
            print("  [OK] Hardware_Error_Status = 0  (래치된 보호 없음)")
        else:
            print(f"  [ERROR] Hardware_Error_Status = {hw}  → 다음 보호 latch 됨:")
            for msg in decode_hw_error(hw):
                print(f"          - {msg}")
            print("          → 전원 사이클 (USB + 모터 전원 30초 차단) 후 재확인 필요")

        temp = values.get("Present_Temperature")
        if temp is not None:
            if temp >= 70:
                print(f"  [HOT]   Present_Temperature = {temp}°C  → 매우 뜨거움. 식힌 후 재시도.")
            elif temp >= 55:
                print(f"  [WARN]  Present_Temperature = {temp}°C  → 주의 (보호 임계 근접).")
            else:
                print(f"  [OK]    Present_Temperature = {temp}°C")

        volt = values.get("Present_Voltage")
        if volt is not None:
            v = volt / 10.0
            if v < 9.0:
                print(f"  [LOW]   Present_Voltage = {v:.1f}V  → 전원 부족 의심.")
            elif v > 14.0:
                print(f"  [HIGH]  Present_Voltage = {v:.1f}V  → 전원 과다.")
            else:
                print(f"  [OK]    Present_Voltage = {v:.1f}V")

        load = values.get("Present_Load")
        if load is not None:
            sign = "(역방향)" if load < 0 else "(정방향)"
            mag = abs(load)
            pct = mag / 10.0
            print(f"  [info]  Present_Load = {load}  → 약 {pct:.0f}% {sign}")
            if pct > 80:
                print("          → 부하 매우 높음. 기구 jam 또는 dead-center 의심.")

        torque = values.get("Torque_Enable")
        moving = values.get("Moving")
        goal = values.get("Goal_Position")
        pos = values.get("Present_Position")
        if torque == 1 and goal is not None and pos is not None:
            diff = goal - pos
            print(f"  [info]  Torque ON, Goal={goal} Present={pos} (diff={diff:+d}) Moving={moving}")
            if abs(diff) > 30 and moving == 0:
                print("          → 명령은 살아있는데 안 움직임. stall 직전 또는 보호 직전 상태.")
        elif torque == 0:
            print("  [info]  Torque OFF 상태. 명령 보내려면 enable 필요.")

    finally:
        if bus.is_connected:
            bus.disconnect(disable_torque=False)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
