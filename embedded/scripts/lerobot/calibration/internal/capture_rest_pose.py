#!/usr/bin/env python
"""현재 leader/follower 관절 각도를 rest pose json 에 저장."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from lerobot.robots.so_follower import SOFollower
from lerobot.robots.so_follower.config_so_follower import SOFollowerRobotConfig
from lerobot.teleoperators.so_leader import SOLeader
from lerobot.teleoperators.so_leader.config_so_leader import SOLeaderTeleopConfig


DEFAULTS = {
    "jitter_deg": 2.0,
    "wiggle_amplitude_deg": 5.0,
    "wiggle_duration_s": 2.0,
    "wiggle_cycles": 2,
    "move_duration_s": 3.0,
    "settle_wait_s": 1.0,
}
ROOT_DIR = Path(__file__).resolve().parents[4]
DEFAULT_CALIBRATION_DIR = ROOT_DIR / "calibration" / "lerobot" / "shared"


def _load_template(output_path: Path) -> dict:
    example_path = output_path.parent / (output_path.name + ".example")
    if example_path.exists():
        return json.loads(example_path.read_text())
    generic_example = output_path.parent / (
        "leader_rest_pose.json.example" if output_path.name.startswith("leader_") else "follower_rest_pose.json.example"
    )
    if generic_example.exists():
        return json.loads(generic_example.read_text())
    return dict(DEFAULTS)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, help="저장할 rest_pose.json 경로")
    parser.add_argument("--role", choices=["leader", "follower"], required=True)
    args = parser.parse_args()

    output_path = Path(args.output)
    role = args.role
    os.environ.setdefault("HF_LEROBOT_CALIBRATION", str(DEFAULT_CALIBRATION_DIR))

    if role == "leader":
        teleop_port = os.environ.get("TELEOP_PORT")
        teleop_id = os.environ.get("TELEOP_ID")
        if not teleop_port or not teleop_id:
            print("TELEOP_PORT, TELEOP_ID 가 환경변수에 없습니다. teleop.env 를 source 하세요.", file=sys.stderr)
            return 2

        print(f"Leader({teleop_id}) @ {teleop_port} 에 연결합니다.")
        device = SOLeader(SOLeaderTeleopConfig(port=teleop_port, id=teleop_id))
        prompt = "\nLeader 암을 원하는 rest 자세로 손으로 잡아주세요.\n준비되면 ENTER 를 누르세요: "
        capture = device.get_action
    else:
        robot_port = os.environ.get("ROBOT_PORT")
        robot_id = os.environ.get("ROBOT_ID")
        if not robot_port or not robot_id:
            print("ROBOT_PORT, ROBOT_ID 가 환경변수에 없습니다. teleop.env 를 source 하세요.", file=sys.stderr)
            return 2

        print(f"Follower({robot_id}) @ {robot_port} 에 연결합니다.")
        device = SOFollower(SOFollowerRobotConfig(port=robot_port, id=robot_id))
        prompt = (
            "\nTeleop 등으로 follower 를 원하는 rest 자세로 맞춰주세요.\n"
            "준비되면 ENTER 를 누르세요: "
        )
        capture = lambda: {k: v for k, v in device.get_observation().items() if k.endswith(".pos")}

    device.connect(calibrate=False)
    try:
        input(prompt)
        action = capture()
    finally:
        device.disconnect()

    # 기존 파일이 있으면 유지하고 pose 만 갱신.
    # 없으면 *.json.example 를 기본 템플릿으로 사용.
    if output_path.exists():
        data = json.loads(output_path.read_text())
    else:
        data = _load_template(output_path)

    data["pose"] = {k: round(float(v), 3) for k, v in action.items()}
    for key, default in DEFAULTS.items():
        data.setdefault(key, default)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")

    print(f"\n저장 완료: {output_path}")
    print(f"{role.capitalize()} joint (deg, gripper%):")
    for k, v in data["pose"].items():
        print(f"  {k}: {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
