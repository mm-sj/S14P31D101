#!/usr/bin/env python
"""Inspect a local LeRobot dataset before replay/train."""

from __future__ import annotations

import argparse
from pathlib import Path

from lerobot.datasets.lerobot_dataset import LeRobotDatasetMetadata
from lerobot.utils.constants import HF_LEROBOT_HOME


def strip_observation_prefix(key: str) -> str:
    prefix = "observation.images."
    return key[len(prefix) :] if key.startswith(prefix) else key


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--root", default=None)
    parser.add_argument(
        "--expected-camera-keys",
        default="",
        help="공백 구분 camera_name 목록. 예: 'front wrist_left wrist_right'",
    )
    args = parser.parse_args()

    root = Path(args.root).expanduser() if args.root else HF_LEROBOT_HOME / args.repo_id
    if not root.exists():
        print("[error] dataset root 가 없습니다.")
        print(f"  root: {root}")
        print("  먼저 짧은 record를 생성하거나 DATASET_ROOT/DATASET_REPO_ID를 확인하세요.")
        return 1

    meta = LeRobotDatasetMetadata(args.repo_id, root=root)

    print("[dataset]")
    print(f"  repo_id        : {args.repo_id}")
    print(f"  root           : {meta.root}")
    print(f"  robot_type     : {meta.robot_type}")
    print(f"  fps            : {meta.fps}")
    print(f"  total_episodes : {meta.total_episodes}")
    print(f"  total_frames   : {meta.total_frames}")
    print(f"  total_tasks    : {meta.total_tasks}")

    print()
    print("[camera features]")
    camera_keys = meta.camera_keys
    if not camera_keys:
        print("  (none)")
    for key in camera_keys:
        ft = meta.features[key]
        print(f"  - {key}: dtype={ft['dtype']} shape={ft.get('shape')}")

    print()
    print("[action/state features]")
    for key in sorted(meta.features):
        if key in camera_keys:
            continue
        ft = meta.features[key]
        if key.startswith("action") or key.startswith("observation.state"):
            names = ft.get("names")
            print(f"  - {key}: dtype={ft['dtype']} shape={ft.get('shape')} names={names}")

    expected = [item for item in args.expected_camera_keys.split() if item]
    if expected:
        actual_short = {strip_observation_prefix(key) for key in camera_keys}
        missing = [key for key in expected if key not in actual_short]
        print()
        print("[expected camera check]")
        print(f"  expected: {expected}")
        print(f"  actual  : {sorted(actual_short)}")
        if missing:
            print(f"  FAIL missing camera keys: {missing}")
            return 2
        print("  OK")

    if meta.total_episodes <= 0:
        print()
        print("FAIL: episode가 없습니다. 먼저 짧은 record를 1개 이상 생성하세요.")
        return 3

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
