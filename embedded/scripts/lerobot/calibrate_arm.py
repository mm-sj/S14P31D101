#!/usr/bin/env python3

from __future__ import annotations

import argparse
from pathlib import Path

from lerobot.robots.so_follower import SOFollower
from lerobot.robots.so_follower.config_so_follower import SOFollowerRobotConfig
from lerobot.teleoperators.so_leader import SOLeader
from lerobot.teleoperators.so_leader.config_so_leader import SOLeaderTeleopConfig


def calibrate_follower(port: str, arm_id: str, calibration_dir: Path) -> None:
    robot = SOFollower(
        SOFollowerRobotConfig(
            port=port,
            id=arm_id,
            calibration_dir=calibration_dir,
            cameras={},
        )
    )
    print(f"[target] follower calibration file: {robot.calibration_fpath}")
    robot.connect(calibrate=True)
    robot.disconnect()


def calibrate_leader(port: str, arm_id: str, calibration_dir: Path) -> None:
    teleop = SOLeader(
        SOLeaderTeleopConfig(
            port=port,
            id=arm_id,
            calibration_dir=calibration_dir,
        )
    )
    print(f"[target] leader calibration file: {teleop.calibration_fpath}")
    teleop.connect(calibrate=True)
    teleop.disconnect()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--role", choices=["follower", "leader"], required=True)
    parser.add_argument("--port", required=True)
    parser.add_argument("--id", required=True)
    parser.add_argument("--calibration-dir", required=True)
    args = parser.parse_args()

    calibration_dir = Path(args.calibration_dir).expanduser().resolve()
    calibration_dir.mkdir(parents=True, exist_ok=True)

    print("[info] calibration root:", calibration_dir)
    print("[info] arm id:", args.id)
    print("[info] port:", args.port)
    print()

    if args.role == "follower":
        calibrate_follower(args.port, args.id, calibration_dir)
    else:
        calibrate_leader(args.port, args.id, calibration_dir)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
