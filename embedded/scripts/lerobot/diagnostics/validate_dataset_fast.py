#!/usr/bin/env python
"""Fast local integrity check for a LeRobot dataset.

This intentionally avoids LeRobotDatasetMetadata/HF datasets loading so it does
not create dataset cache locks and runs much faster than replay/record.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pyarrow.parquet as pq
from lerobot.utils.constants import HF_LEROBOT_HOME


def video_keys_from_features(features: dict) -> list[str]:
    return [
        key
        for key, value in sorted(features.items())
        if key.startswith("observation.images.") and value.get("dtype") == "video"
    ]


def strip_image_prefix(key: str) -> str:
    prefix = "observation.images."
    return key[len(prefix) :] if key.startswith(prefix) else key


def parquet_paths(root: Path, rel: str) -> list[Path]:
    base = root / rel
    return sorted(base.glob("chunk-*/file-*.parquet"))


def read_episode_rows(paths: list[Path]) -> list[dict]:
    rows: list[dict] = []
    for path in paths:
      table = pq.read_table(path)
      data = table.to_pylist()
      rows.extend(data)
    return rows


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--root", default=None)
    parser.add_argument("--expected-camera-keys", default="")
    parser.add_argument("--min-video-bytes", type=int, default=1024)
    args = parser.parse_args()

    root = Path(args.root).expanduser() if args.root else HF_LEROBOT_HOME / args.repo_id
    info_path = root / "meta" / "info.json"
    problems: list[str] = []
    warnings: list[str] = []

    if not root.exists():
        print(f"[FAIL] dataset root가 없습니다: {root}")
        return 1
    if not info_path.exists():
        print(f"[FAIL] meta/info.json이 없습니다: {info_path}")
        return 1

    info = json.loads(info_path.read_text())
    total_episodes = int(info.get("total_episodes", -1))
    total_frames = int(info.get("total_frames", -1))
    fps = info.get("fps", "unknown")
    video_keys = video_keys_from_features(info.get("features", {}))

    expected = [item for item in args.expected_camera_keys.split() if item]
    if expected:
        actual_short = {strip_image_prefix(key) for key in video_keys}
        missing = [key for key in expected if key not in actual_short]
        if missing:
            problems.append(f"missing camera feature keys: {missing}")

    episode_files = parquet_paths(root, "meta/episodes")
    data_files = parquet_paths(root, "data")

    try:
        episode_rows = read_episode_rows(episode_files)
    except Exception as exc:  # noqa: BLE001 - surface the exact broken file reader error
        print(f"[FAIL] episode metadata parquet 읽기 실패: {exc}")
        return 2

    if len(episode_rows) != total_episodes:
        problems.append(
            f"episode rows({len(episode_rows)}) != meta/info total_episodes({total_episodes})"
        )
    if len(data_files) != total_episodes:
        problems.append(f"data parquet files({len(data_files)}) != total_episodes({total_episodes})")

    lengths_sum = 0
    seen_episode_indices: set[int] = set()
    for row in sorted(episode_rows, key=lambda item: int(item["episode_index"])):
        episode_index = int(row["episode_index"])
        length = int(row["length"])
        lengths_sum += length
        if episode_index in seen_episode_indices:
            problems.append(f"duplicate episode_index={episode_index}")
        seen_episode_indices.add(episode_index)

        data_chunk = int(row["data/chunk_index"])
        data_file = int(row["data/file_index"])
        data_path = root / "data" / f"chunk-{data_chunk:03d}" / f"file-{data_file:03d}.parquet"
        if not data_path.exists():
            problems.append(f"episode {episode_index}: missing data parquet {data_path}")
        else:
            try:
                rows = pq.read_metadata(data_path).num_rows
            except Exception as exc:  # noqa: BLE001
                problems.append(f"episode {episode_index}: data parquet unreadable: {exc}")
            else:
                if rows != length:
                    problems.append(
                        f"episode {episode_index}: data rows({rows}) != episode length({length})"
                    )

        for video_key in video_keys:
            chunk_key = f"videos/{video_key}/chunk_index"
            file_key = f"videos/{video_key}/file_index"
            if chunk_key not in row or file_key not in row:
                problems.append(f"episode {episode_index}: missing metadata for {video_key}")
                continue
            chunk_index = int(row[chunk_key])
            file_index = int(row[file_key])
            video_path = (
                root
                / "videos"
                / video_key
                / f"chunk-{chunk_index:03d}"
                / f"file-{file_index:03d}.mp4"
            )
            if not video_path.exists():
                problems.append(f"episode {episode_index}: missing video {video_path}")
                continue
            size = video_path.stat().st_size
            if size < args.min_video_bytes:
                problems.append(
                    f"episode {episode_index}: suspicious small video {video_path} ({size} bytes)"
                )

    if lengths_sum != total_frames:
        problems.append(f"sum episode lengths({lengths_sum}) != meta/info total_frames({total_frames})")

    expected_indices = set(range(total_episodes))
    if seen_episode_indices != expected_indices:
        missing = sorted(expected_indices - seen_episode_indices)
        extra = sorted(seen_episode_indices - expected_indices)
        problems.append(f"episode index mismatch missing={missing} extra={extra}")

    print("[dataset fast validate]")
    print(f"  repo_id        : {args.repo_id}")
    print(f"  root           : {root}")
    print(f"  fps            : {fps}")
    print(f"  total_episodes : {total_episodes}")
    print(f"  total_frames   : {total_frames}")
    print(f"  episode rows   : {len(episode_rows)}")
    print(f"  data files     : {len(data_files)}")
    print(f"  video keys     : {', '.join(video_keys) if video_keys else '(none)'}")
    for video_key in video_keys:
        count = len(list((root / "videos" / video_key).glob("chunk-*/file-*.mp4")))
        print(f"  video files    : {video_key} = {count}")

    if warnings:
        print()
        print("[warnings]")
        for item in warnings:
            print(f"  - {item}")

    if problems:
        print()
        print("[FAIL]")
        for item in problems:
            print(f"  - {item}")
        return 2

    print()
    print("[OK] dataset structure looks consistent.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
