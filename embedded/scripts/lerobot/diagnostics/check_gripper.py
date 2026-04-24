#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
from pathlib import Path

from lerobot.motors import Motor, MotorNormMode
from lerobot.motors.feetech import FeetechMotorsBus


def read_motor(port: str) -> dict[str, int | str]:
    bus = FeetechMotorsBus(
        port=port,
        motors={"gripper": Motor(6, "sts3215", MotorNormMode.RANGE_0_100)},
    )
    out: dict[str, int | str] = {}
    try:
        bus.connect()
        for reg in ["Present_Position", "Min_Position_Limit", "Max_Position_Limit",
                    "Homing_Offset", "Torque_Enable", "Operating_Mode",
                    "Present_Voltage", "Present_Temperature"]:
            try:
                out[reg] = int(bus.read(reg, "gripper", normalize=False, num_retry=1))
            except Exception as exc:
                out[reg] = f"ERR ({exc})"
    finally:
        try:
            if bus.is_connected:
                bus.disconnect(disable_torque=False)
        except Exception:
            pass
    return out


def read_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text())
    except Exception as exc:
        return {"_error": str(exc)}


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--port", required=True)
    p.add_argument("--json", required=True)
    p.add_argument("--label", default="gripper")
    args = p.parse_args()

    motor = read_motor(args.port)
    print()
    print(f"  [모터 EEPROM]  ({args.port})")
    for k in ["Present_Position", "Min_Position_Limit", "Max_Position_Limit",
              "Homing_Offset", "Torque_Enable", "Operating_Mode",
              "Present_Voltage", "Present_Temperature"]:
        print(f"    {k:25} = {motor.get(k)}")

    cal = read_json(Path(args.json))
    print()
    print(f"  [캘리브레이션 JSON]  ({args.json})")
    if cal is None:
        print("    파일 없음")
    elif "_error" in cal:
        print(f"    JSON 파싱 에러: {cal['_error']}")
    else:
        g = cal.get("gripper", {})
        for k in ["id", "drive_mode", "homing_offset", "range_min", "range_max"]:
            print(f"    gripper.{k:18} = {g.get(k)}")

    print()
    print(f"  [진단]")
    issues = []

    minlim = motor.get("Min_Position_Limit")
    maxlim = motor.get("Max_Position_Limit")
    if isinstance(minlim, int) and isinstance(maxlim, int):
        eep_range = maxlim - minlim
        if eep_range < 100:
            issues.append(f"⚠ EEPROM LOCKED  (Min={minlim}, Max={maxlim}, range={eep_range})")
            issues.append("  → 'reset_gripper_limits.py --apply' 로 풀어야 함")
        else:
            print(f"    [OK] EEPROM 범위 {eep_range} (정상)")

    if cal and "gripper" in cal:
        g = cal["gripper"]
        rmin = g.get("range_min")
        rmax = g.get("range_max")
        if isinstance(rmin, (int, float)) and isinstance(rmax, (int, float)):
            json_range = rmax - rmin
            if json_range < 100:
                issues.append(f"⚠ JSON 범위 너무 좁음  (range_min={rmin}, range_max={rmax}, range={json_range})")
                issues.append("  → calibration 다시 진행 필요")
            else:
                print(f"    [OK] JSON 범위 {json_range} (정상)")

        cur = motor.get("Present_Position")
        if isinstance(cur, int) and isinstance(rmin, (int, float)) and isinstance(rmax, (int, float)):
            if cur < rmin - 50 or cur > rmax + 50:
                issues.append(f"⚠ 현재 위치({cur}) 가 JSON 범위 [{rmin}~{rmax}] 밖에 있음")
                issues.append("  → 그리퍼가 dead-center 또는 mechanical limit 에 박혔을 가능성")

    if issues:
        for line in issues:
            print(f"    {line}")
    else:
        print("    [OK] 그리퍼 상태 정상")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
