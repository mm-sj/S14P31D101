#!/usr/bin/env python3
"""Run teleop while recording follower motor load samples to a CSV file."""

from __future__ import annotations

import argparse
import csv
import os
import signal
import subprocess
import sys
import time
from pathlib import Path


MOTOR_ORDER = (
    "shoulder_pan",
    "shoulder_lift",
    "elbow_flex",
    "wrist_flex",
    "wrist_roll",
    "gripper",
)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _timestamp() -> str:
    return time.strftime("%Y%m%d_%H%M%S")


def _parse_motors(raw: str) -> str:
    raw = raw.strip()
    if not raw or raw == "all":
        return "all"
    motors = [motor.strip() for motor in raw.split(",") if motor.strip()]
    unknown = sorted(set(motors) - set(MOTOR_ORDER))
    if unknown:
        raise ValueError(f"unknown motors: {', '.join(unknown)}")
    return ",".join(motors)


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = (len(ordered) - 1) * pct
    lower = int(index)
    upper = min(lower + 1, len(ordered) - 1)
    weight = index - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def _summarize(csv_path: Path) -> int:
    if not csv_path.is_file() or csv_path.stat().st_size == 0:
        print(f"[error] 측정 CSV가 비어 있습니다: {csv_path}", file=sys.stderr)
        return 1

    loads_by_motor: dict[str, list[float]] = {motor: [] for motor in MOTOR_ORDER}
    velocities_by_motor: dict[str, list[float]] = {motor: [] for motor in MOTOR_ORDER}
    row_count = 0

    with csv_path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            motor = row.get("motor", "")
            if motor not in loads_by_motor:
                continue
            row_count += 1
            loads_by_motor[motor].append(float(row["load_pct"]))
            velocities_by_motor[motor].append(abs(float(row["velocity_raw_per_s"])))

    if row_count == 0:
        print(f"[error] 측정 가능한 row가 없습니다: {csv_path}", file=sys.stderr)
        return 1

    print()
    print("=" * 54)
    print("Peak load summary")
    print("=" * 54)
    print(f"csv: {csv_path}")
    print()
    print("motor             samples   peak_load   p95_load   peak_vel(raw/s)")
    for motor in MOTOR_ORDER:
        loads = loads_by_motor[motor]
        velocities = velocities_by_motor[motor]
        if not loads:
            continue
        print(
            f"{motor:<16} {len(loads):>7}   "
            f"{max(loads):>8.1f}%   {_percentile(loads, 0.95):>7.1f}%   "
            f"{max(velocities):>15.1f}"
        )

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="SO-101 teleop 중 관절별 peak load 측정")
    parser.add_argument(
        "side",
        nargs="?",
        default=os.environ.get("ARM_SIDE", "right"),
        choices=["left", "right"],
        help="측정할 arm side (기본: ARM_SIDE 또는 right)",
    )
    parser.add_argument(
        "--motors",
        default="all",
        help="all 또는 콤마 구분 motor 목록 (예: shoulder_lift,elbow_flex)",
    )
    parser.add_argument("--interval-s", type=float, default=0.2, help="CSV 샘플 간격 초")
    parser.add_argument("--output-dir", default="/tmp", help="CSV 출력 디렉터리")
    parser.add_argument("--output", default="", help="CSV 출력 파일 경로를 직접 지정")
    parser.add_argument(
        "--with-cameras",
        action="store_true",
        help="카메라 포함 teleop으로 측정합니다. 기본은 빠른 teleop입니다.",
    )
    args = parser.parse_args()

    motors = _parse_motors(args.motors)
    output = Path(args.output).expanduser() if args.output else Path(args.output_dir) / (
        f"peak_load_{args.side}_{_timestamp()}.csv"
    )

    env = os.environ.copy()
    env["ARM_SIDE"] = args.side
    env["SO101_TELEOP_DIAG_ENABLE"] = env.get("SO101_TELEOP_DIAG_ENABLE", "true")
    env["SO101_TELEOP_DIAG_MOTORS"] = motors
    env["SO101_PEAK_LOAD_LOG_PATH"] = str(output)
    env["SO101_PEAK_LOAD_MOTORS"] = motors
    env["SO101_PEAK_LOAD_INTERVAL_S"] = str(args.interval_s)
    env["TELEOP_ENABLE_CAMERAS"] = "true" if args.with_cameras else "false"

    root = _repo_root()
    cmd = [str(root / "scripts/lerobot/10_run_teleop.sh")]

    print("[measure] teleop peak load 측정을 시작합니다.")
    print(f"  side      : {args.side}")
    print(f"  motors    : {motors}")
    print(f"  interval  : {args.interval_s}s")
    print(f"  csv       : {output}")
    print()
    print("종료하려면 Ctrl+C 를 누르세요. 종료 후 요약이 출력됩니다.")
    print()

    proc = subprocess.Popen(cmd, cwd=root, env=env)
    try:
        return_code = proc.wait()
    except KeyboardInterrupt:
        proc.send_signal(signal.SIGINT)
        return_code = proc.wait()

    summary_status = _summarize(output)
    if return_code not in (0, 130):
        print(f"[warn] teleop 종료 코드: {return_code}", file=sys.stderr)
    clean_exit_codes = {0, 130, -signal.SIGINT}
    return summary_status if summary_status != 0 else (0 if return_code in clean_exit_codes else return_code)


if __name__ == "__main__":
    raise SystemExit(main())
