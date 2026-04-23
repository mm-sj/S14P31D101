#!/usr/bin/env python3

from __future__ import annotations

import argparse
import time

from lerobot.motors import Motor, MotorNormMode
from lerobot.motors.feetech import FeetechMotorsBus, OperatingMode


def try_direction(bus: FeetechMotorsBus, start: int, sign: int, max_delta: int, step: int, dwell: float, load_limit: int) -> int:
    last = start
    stalled_count = 0
    for delta in range(step, max_delta + 1, step):
        target = max(0, min(4095, start + sign * delta))
        bus.write("Goal_Position", "gripper", target, normalize=False, num_retry=1)
        time.sleep(dwell)
        try:
            cur = int(bus.read("Present_Position", "gripper", normalize=False, num_retry=1))
            load = int(bus.read("Present_Load", "gripper", normalize=False, num_retry=1))
        except Exception as exc:
            print(f"  [!] 통신 에러 — 즉시 중단: {exc}")
            try:
                bus.disable_torque("gripper", num_retry=1)
            except Exception:
                pass
            return last
        moved = cur - last
        load_pct = (load & 0x3FF) / 1023 * 100
        print(f"  goal={target:>4}  present={cur:>4}  moved={moved:+d}  load={load_pct:.0f}%")

        if load_pct > load_limit:
            print(f"  [SAFETY] load {load_pct:.0f}% > {load_limit}% — 즉시 토크 차단하고 중단")
            bus.disable_torque("gripper", num_retry=1)
            return cur

        if abs(moved) < 2:
            stalled_count += 1
            if stalled_count >= 2:
                print("  [SAFETY] 2회 연속 안 움직임 — mechanical stop 의심, 중단")
                bus.disable_torque("gripper", num_retry=1)
                return cur
        else:
            stalled_count = 0

        last = cur
    return last


def main() -> int:
    parser = argparse.ArgumentParser(description="그리퍼를 raw motor 명령으로 강제로 엽니다 (calibration 무시).")
    parser.add_argument("--port", required=True, help="예: /dev/ttyACM0")
    parser.add_argument("--max-delta", type=int, default=1500, help="현재 위치에서 시도할 최대 raw 변위")
    parser.add_argument("--step", type=int, default=50, help="한번에 보낼 변위 step")
    parser.add_argument("--dwell-s", type=float, default=0.3, help="step 사이 대기 시간")
    parser.add_argument("--direction", choices=["up", "down", "auto"], default="auto",
                        help="열림 방향. 'auto'는 양쪽 다 시도")
    parser.add_argument("--load-limit", type=int, default=40,
                        help="이 부하%(0-100) 넘으면 즉시 토크 차단. 기본 40%%")
    args = parser.parse_args()

    bus = FeetechMotorsBus(
        port=args.port,
        motors={"gripper": Motor(6, "sts3215", MotorNormMode.RANGE_0_100)},
    )
    bus.connect()
    try:
        cur = int(bus.read("Present_Position", "gripper", normalize=False, num_retry=1))
        print(f"[start] present_position = {cur}")

        bus.write("Operating_Mode", "gripper", OperatingMode.POSITION.value, normalize=False, num_retry=1)
        op_mode = int(bus.read("Operating_Mode", "gripper", normalize=False, num_retry=1))
        print(f"[verify] Operating_Mode after write = {op_mode}  (expected {OperatingMode.POSITION.value})")

        bus.enable_torque("gripper", num_retry=1)
        torque = int(bus.read("Torque_Enable", "gripper", normalize=False, num_retry=1))
        print(f"[verify] Torque_Enable after enable = {torque}  (expected 1)")
        if torque != 1:
            print("[!] 토크가 enable되지 않았습니다. 모터가 이상한 상태입니다.")
            print("    → 모터 전원 어댑터까지 완전히 분리 후 다시 시도하세요.")
            return 1

        if args.direction in ("up", "auto"):
            print(f"\n[try +] {cur} → {cur + args.max_delta} 방향  (load_limit={args.load_limit}%)")
            try_direction(bus, cur, +1, args.max_delta, args.step, args.dwell_s, args.load_limit)
            bus.enable_torque("gripper", num_retry=1)

        if args.direction in ("down", "auto"):
            cur2 = int(bus.read("Present_Position", "gripper", normalize=False, num_retry=1))
            print(f"\n[try -] {cur2} → {cur2 - args.max_delta} 방향  (load_limit={args.load_limit}%)")
            try_direction(bus, cur2, -1, args.max_delta, args.step, args.dwell_s, args.load_limit)

        final = int(bus.read("Present_Position", "gripper", normalize=False, num_retry=1))
        print(f"\n[done] present_position = {final}  (시작값 {cur} 대비 {final - cur:+d})")
        print("[done] 토크는 끄고 종료합니다.")
        bus.disable_torque("gripper", num_retry=1)
    finally:
        if bus.is_connected:
            bus.disconnect(disable_torque=False)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
