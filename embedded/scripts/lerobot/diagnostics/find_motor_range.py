#!/usr/bin/env python3

from __future__ import annotations

import argparse
import glob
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


def clear() -> None:
    print("\x1b[2J\x1b[H", end="")


def resolve_ports(arg_port: str) -> list[str]:
    if arg_port == "all":
        ports = sorted(
            glob.glob("/dev/so101_*") + glob.glob("/dev/ttyACM*") + glob.glob("/dev/ttyUSB*")
        )
        if not ports:
            raise SystemExit("연결된 시리얼 포트를 찾지 못했습니다.")
        return ports
    return [p.strip() for p in arg_port.split(",") if p.strip()]


def main() -> int:
    parser = argparse.ArgumentParser(
        description="여러 포트의 모터를 손으로 끝에서 끝까지 움직이면서 raw min/max 를 추적합니다."
    )
    parser.add_argument("--port", required=True,
                        help="예: /dev/so101_left / /dev/so101_left,/dev/so101_right / all (전 포트)")
    parser.add_argument("--motor", default="all",
                        choices=["all"] + MOTOR_ORDER,
                        help="추적할 모터. 기본은 모든 모터")
    parser.add_argument("--interval", type=float, default=0.1, help="갱신 주기(초)")
    parser.add_argument("--no-disable-torque", action="store_true",
                        help="시작 시 torque off 를 하지 않습니다")
    args = parser.parse_args()

    targets = MOTOR_ORDER if args.motor == "all" else [args.motor]
    ports = resolve_ports(args.port)

    print(f"[info] 연결할 포트: {ports}")

    buses: dict[str, FeetechMotorsBus] = {}
    failed: list[str] = []
    for p in ports:
        try:
            b = make_bus(p)
            b.connect()
            if not args.no_disable_torque:
                b.disable_torque()
            buses[p] = b
            print(f"  [ok]  {p}")
        except Exception as exc:
            failed.append(p)
            print(f"  [fail] {p}  → {exc}")

    if not buses:
        raise SystemExit("연결 가능한 포트가 없습니다.")

    if not args.no_disable_torque:
        print("[info] 모든 모터 torque OFF — 손으로 자유롭게 움직이세요.")

    min_vals: dict[tuple[str, str], int] = {}
    max_vals: dict[tuple[str, str], int] = {}

    print(f"[info] 추적 시작. {targets} 를 끝에서 끝까지 움직이세요.")
    print("[info] 충분히 움직였으면 Ctrl+C 로 종료.")
    print()
    time.sleep(1)

    try:
        while True:
            clear()
            print(f"포트 {len(buses)}개 동시 추적   (Ctrl+C 로 종료)")
            print()
            for port, bus in buses.items():
                print(f"━━━ {port} ━━━")
                try:
                    positions = bus.sync_read("Present_Position", targets, normalize=False)
                except Exception as exc:
                    print(f"  read error: {exc}")
                    continue
                print(f"  {'motor':<14} {'id':>2} {'now':>6} {'min':>6} {'max':>6} {'range':>7}")
                for motor in targets:
                    raw = int(positions[motor])
                    key = (port, motor)
                    min_vals[key] = min(min_vals.get(key, raw), raw)
                    max_vals[key] = max(max_vals.get(key, raw), raw)
                    rng = max_vals[key] - min_vals[key]
                    marker = "  ◀" if motor == "gripper" else ""
                    print(f"  {motor:<14} {bus.motors[motor].id:>2} "
                          f"{raw:>6} {min_vals[key]:>6} {max_vals[key]:>6} {rng:>7}{marker}")
                print()
            print("[tip] 그리퍼: 완전 열기 ↔ 완전 닫기 반복하면 정확한 range 측정 가능.")
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print()
        print("=" * 60)
        print("[최종 측정 결과]")
        print("=" * 60)
        for port in buses.keys():
            print(f"\n▶ {port}")
            for motor in targets:
                key = (port, motor)
                if key in min_vals:
                    rng = max_vals[key] - min_vals[key]
                    print(f"  {motor:<14} min={min_vals[key]:>5}  max={max_vals[key]:>5}  range={rng:>5}")
        if failed:
            print()
            print(f"[skip] 연결 실패 포트: {failed}")
    finally:
        for bus in buses.values():
            try:
                if bus.is_connected:
                    bus.disconnect(disable_torque=False)
            except Exception:
                pass

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
