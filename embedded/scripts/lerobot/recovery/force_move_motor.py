#!/usr/bin/env python3

from __future__ import annotations

import argparse
import time
from collections.abc import Sequence

from lerobot.motors import Motor, MotorNormMode
from lerobot.motors.feetech import FeetechMotorsBus, OperatingMode


MOTOR_ID_BY_NAME = {
    "shoulder_pan": 1,
    "shoulder_lift": 2,
    "elbow_flex": 3,
    "wrist_flex": 4,
    "wrist_roll": 5,
    "gripper": 6,
}


def norm_mode_for_motor(motor_name: str) -> MotorNormMode:
    return MotorNormMode.RANGE_0_100 if motor_name == "gripper" else MotorNormMode.DEGREES


def normalize_direction(raw: str) -> str:
    value = raw.lower()
    mapping = {
        "auto": "auto",
        "positive": "positive",
        "negative": "negative",
        "up": "positive",
        "down": "negative",
        "+": "positive",
        "-": "negative",
    }
    if value not in mapping:
        raise argparse.ArgumentTypeError(
            "--direction 은 auto, positive, negative (또는 up/down, +/-) 중 하나여야 합니다."
        )
    return mapping[value]


def try_direction(
    bus: FeetechMotorsBus,
    motor_name: str,
    start: int,
    sign: int,
    max_delta: int,
    step: int,
    dwell: float,
    load_limit: int,
) -> int:
    last = start
    stalled_count = 0
    for delta in range(step, max_delta + 1, step):
        target = max(0, min(4095, start + sign * delta))
        bus.write("Goal_Position", motor_name, target, normalize=False, num_retry=1)
        time.sleep(dwell)
        try:
            cur = int(bus.read("Present_Position", motor_name, normalize=False, num_retry=1))
            load = int(bus.read("Present_Load", motor_name, normalize=False, num_retry=1))
        except Exception as exc:
            print(f"  [!] 통신 에러 — 즉시 중단: {exc}")
            try:
                bus.disable_torque(motor_name, num_retry=1)
            except Exception:
                pass
            return last

        moved = cur - last
        # LeRobot already decodes Present_Load as signed 0.1% units.
        load_pct = abs(load) / 10.0
        print(f"  goal={target:>4}  present={cur:>4}  moved={moved:+d}  load={load_pct:.0f}%")

        if load_pct > load_limit:
            print(f"  [SAFETY] load {load_pct:.0f}% > {load_limit}% — 즉시 토크 차단하고 중단")
            bus.disable_torque(motor_name, num_retry=1)
            return cur

        if abs(moved) < 2:
            stalled_count += 1
            if stalled_count >= 2:
                print("  [SAFETY] 2회 연속 안 움직임 — mechanical stop 또는 jam 의심, 중단")
                bus.disable_torque(motor_name, num_retry=1)
                return cur
        else:
            stalled_count = 0

        last = cur
    return last


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="지정 모터에 raw position 명령을 조금씩 보내 stuck/jam 상태를 풀어보는 recovery 도구"
    )
    parser.add_argument("--port", required=True, help="예: /dev/so101_left")
    parser.add_argument(
        "--motor",
        required=True,
        choices=list(MOTOR_ID_BY_NAME.keys()),
        help="움직일 모터 이름 (예: elbow_flex, gripper)",
    )
    parser.add_argument(
        "--id",
        type=int,
        default=None,
        help="모터 ID 직접 지정 (기본: 모터 이름에 맞는 1~6)",
    )
    parser.add_argument("--max-delta", type=int, default=1500, help="현재 위치에서 시도할 최대 raw 변위")
    parser.add_argument("--step", type=int, default=50, help="한번에 보낼 raw 변위 step")
    parser.add_argument("--dwell-s", type=float, default=0.3, help="step 사이 대기 시간")
    parser.add_argument(
        "--direction",
        type=normalize_direction,
        default="auto",
        help="positive/negative/auto 또는 up/down, +/-",
    )
    parser.add_argument(
        "--load-limit",
        type=int,
        default=40,
        help="이 부하%(0-100) 넘으면 즉시 토크 차단. 기본 40%%",
    )
    args = parser.parse_args(argv)

    motor_id = args.id if args.id is not None else MOTOR_ID_BY_NAME[args.motor]
    bus = FeetechMotorsBus(
        port=args.port,
        motors={args.motor: Motor(motor_id, "sts3215", norm_mode_for_motor(args.motor))},
    )

    print(f"[start] port={args.port} motor={args.motor} id={motor_id}")
    bus.connect()
    try:
        cur = int(bus.read("Present_Position", args.motor, normalize=False, num_retry=1))
        print(f"[start] present_position = {cur}")

        bus.write("Operating_Mode", args.motor, OperatingMode.POSITION.value, normalize=False, num_retry=1)
        op_mode = int(bus.read("Operating_Mode", args.motor, normalize=False, num_retry=1))
        print(f"[verify] Operating_Mode after write = {op_mode}  (expected {OperatingMode.POSITION.value})")

        bus.enable_torque(args.motor, num_retry=1)
        torque = int(bus.read("Torque_Enable", args.motor, normalize=False, num_retry=1))
        print(f"[verify] Torque_Enable after enable = {torque}  (expected 1)")
        if torque != 1:
            print("[!] 토크가 enable되지 않았습니다. 모터가 이상한 상태입니다.")
            print("    → USB + 모터 전원 어댑터를 완전히 분리한 뒤 다시 시도하세요.")
            return 1

        if args.direction in ("positive", "auto"):
            print(
                f"\n[try +] {cur} → {cur + args.max_delta} 방향"
                f"  (motor={args.motor}, load_limit={args.load_limit}%)"
            )
            try_direction(
                bus, args.motor, cur, +1, args.max_delta, args.step, args.dwell_s, args.load_limit
            )
            bus.enable_torque(args.motor, num_retry=1)

        if args.direction in ("negative", "auto"):
            cur2 = int(bus.read("Present_Position", args.motor, normalize=False, num_retry=1))
            print(
                f"\n[try -] {cur2} → {cur2 - args.max_delta} 방향"
                f"  (motor={args.motor}, load_limit={args.load_limit}%)"
            )
            try_direction(
                bus, args.motor, cur2, -1, args.max_delta, args.step, args.dwell_s, args.load_limit
            )

        final = int(bus.read("Present_Position", args.motor, normalize=False, num_retry=1))
        print(f"\n[done] present_position = {final}  (시작값 {cur} 대비 {final - cur:+d})")
        print("[done] 토크는 끄고 종료합니다.")
        bus.disable_torque(args.motor, num_retry=1)
    finally:
        if bus.is_connected:
            bus.disconnect(disable_torque=False)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
