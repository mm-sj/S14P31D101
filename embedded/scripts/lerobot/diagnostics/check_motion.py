#!/usr/bin/env python3

from __future__ import annotations

import argparse
import time
from pathlib import Path

from lerobot.robots.so_follower import SOFollower
from lerobot.robots.so_follower.config_so_follower import SOFollowerRobotConfig
from lerobot.teleoperators.so_leader import SOLeader
from lerobot.teleoperators.so_leader.config_so_leader import SOLeaderTeleopConfig


def interpolate_triplet(current: float, amplitude_deg: float) -> list[float]:
    return [current + amplitude_deg, current - amplitude_deg, current]


def move_follower(port: str, robot_id: str, calibration_dir: str, amplitude_deg: float, dwell_s: float) -> None:
    follower = SOFollower(
        SOFollowerRobotConfig(
            port=port,
            id=robot_id,
            calibration_dir=Path(calibration_dir),
            cameras={},
        )
    )
    follower.connect(calibrate=False)
    try:
        obs = follower.get_observation()
        current = obs["shoulder_pan.pos"]
        for target in interpolate_triplet(current, amplitude_deg):
            follower.send_action(
                {
                    "shoulder_pan.pos": target,
                    "shoulder_lift.pos": obs["shoulder_lift.pos"],
                    "elbow_flex.pos": obs["elbow_flex.pos"],
                    "wrist_flex.pos": obs["wrist_flex.pos"],
                    "wrist_roll.pos": obs["wrist_roll.pos"],
                    "gripper.pos": obs["gripper.pos"],
                }
            )
            time.sleep(dwell_s)
    finally:
        follower.disconnect()


def move_leader(port: str, teleop_id: str, calibration_dir: str, amplitude_deg: float, dwell_s: float) -> None:
    leader = SOLeader(
        SOLeaderTeleopConfig(
            port=port,
            id=teleop_id,
            calibration_dir=Path(calibration_dir),
        )
    )
    leader.connect(calibrate=False)
    try:
        current = leader.get_action()
        leader.bus.enable_torque()
        try:
            for target in interpolate_triplet(current["shoulder_pan.pos"], amplitude_deg):
                leader.bus.sync_write(
                    "Goal_Position",
                    {
                        "shoulder_pan": target,
                        "shoulder_lift": current["shoulder_lift.pos"],
                        "elbow_flex": current["elbow_flex.pos"],
                        "wrist_flex": current["wrist_flex.pos"],
                        "wrist_roll": current["wrist_roll.pos"],
                        "gripper": current["gripper.pos"],
                    },
                )
                time.sleep(dwell_s)
        finally:
            leader.bus.disable_torque()
    finally:
        leader.disconnect()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--robot-port", required=True)
    parser.add_argument("--robot-id", required=True)
    parser.add_argument("--teleop-port", required=True)
    parser.add_argument("--teleop-id", required=True)
    parser.add_argument("--robot-calibration-dir", required=True)
    parser.add_argument("--teleop-calibration-dir", required=True)
    parser.add_argument("--amplitude-deg", type=float, default=5.0)
    parser.add_argument("--dwell-s", type=float, default=0.5)
    args = parser.parse_args()

    print("[motion] follower 확인: shoulder_pan 을 작게 좌우로 움직입니다.")
    move_follower(
        args.robot_port,
        args.robot_id,
        args.robot_calibration_dir,
        args.amplitude_deg,
        args.dwell_s,
    )
    print("[motion] follower 확인 완료")
    print()

    print("[motion] leader 확인: shoulder_pan 을 작게 좌우로 움직입니다.")
    move_leader(
        args.teleop_port,
        args.teleop_id,
        args.teleop_calibration_dir,
        args.amplitude_deg,
        args.dwell_s,
    )
    print("[motion] leader 확인 완료")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
