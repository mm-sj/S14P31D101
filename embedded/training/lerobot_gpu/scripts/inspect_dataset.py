#!/usr/bin/env python
"""Inspect a LeRobot dataset before GPU training."""

from __future__ import annotations

import argparse
from pathlib import Path

from lerobot.datasets.lerobot_dataset import LeRobotDataset, LeRobotDatasetMetadata
from lerobot.utils.constants import HF_LEROBOT_HOME


def _short_camera_key(key: str) -> str:
    prefix = "observation.images."
    return key[len(prefix) :] if key.startswith(prefix) else key


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--root", default=None)
    parser.add_argument("--expected-camera-keys", default="")
    parser.add_argument(
        "--update",
        action="store_true",
        help="Sync local dataset cache from HuggingFace Hub before inspecting.",
    )
    args = parser.parse_args()

    root = Path(args.root).expanduser() if args.root else HF_LEROBOT_HOME / args.repo_id
    if args.update:
        print("[sync]")
        print(f"  repo_id : {args.repo_id}")
        print(f"  root    : {root}")
        print("  mode    : force_cache_sync=True, download_videos=True")
        dataset = LeRobotDataset(
            repo_id=args.repo_id,
            root=root,
            force_cache_sync=True,
            download_videos=True,
        )
        meta = dataset.meta
    else:
        meta = LeRobotDatasetMetadata(args.repo_id, root=root if root.exists() else None)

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
    camera_keys = list(meta.camera_keys)
    if not camera_keys:
        print("  (none)")
    for key in camera_keys:
        feature = meta.features[key]
        print(f"  - {key}: dtype={feature['dtype']} shape={feature.get('shape')}")

    print()
    print("[action/state features]")
    for key in sorted(meta.features):
        if key in camera_keys:
            continue
        if key.startswith("action") or key.startswith("observation.state"):
            feature = meta.features[key]
            print(
                f"  - {key}: dtype={feature['dtype']} "
                f"shape={feature.get('shape')} names={feature.get('names')}"
            )

    expected = [item for item in args.expected_camera_keys.split() if item]
    if expected:
        actual = {_short_camera_key(key) for key in camera_keys}
        missing = [key for key in expected if key not in actual]
        print()
        print("[expected camera check]")
        print(f"  expected: {expected}")
        print(f"  actual  : {sorted(actual)}")
        if missing:
            print(f"  FAIL missing camera keys: {missing}")
            return 2
        print("  OK")

    if meta.total_episodes <= 0:
        print()
        print("FAIL: dataset has no episodes")
        return 3
    if meta.total_frames <= 0:
        print()
        print("FAIL: dataset has no frames")
        return 4

    print()
    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
