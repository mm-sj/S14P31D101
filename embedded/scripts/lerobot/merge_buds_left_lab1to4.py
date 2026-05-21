"""buds_left_la1~la4 + lb1~lb4 통합 dataset 생성.

la1to4 (A 배치) + lb1to4 (B 배치) 를 합쳐 한 dataset 으로.
출력: ssafy-d101/buds_left_lab1to4

사용법:
    python scripts/lerobot/merge_buds_left_lab1to4.py [--dry-run]
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from lerobot.datasets.lerobot_dataset import LeRobotDataset
from lerobot.datasets.dataset_tools import merge_datasets

LOGGER = logging.getLogger("merge_buds_left_lab")
LEROBOT_ROOT = Path.home() / ".cache" / "huggingface" / "lerobot"

OUTPUT_REPO_ID = "ssafy-d101/buds_left_lab1to4"

SOURCES: list[str] = [
    "ssafy-d101/buds_left_la1",  # 10 ep / 7394 frames
    "ssafy-d101/buds_left_la2",  # 10 ep / 7543 frames
    "ssafy-d101/buds_left_la3",  # 10 ep / 7231 frames
    "ssafy-d101/buds_left_la4",  # 10 ep / 7484 frames
    "ssafy-d101/buds_left_lb1",  # 10 ep / 7829 frames
    "ssafy-d101/buds_left_lb2",  # 10 ep / 7433 frames
    "ssafy-d101/buds_left_lb3",  # 10 ep / 7430 frames
    "ssafy-d101/buds_left_lb4",  # 15 ep / 11393 frames
]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )
    logging.getLogger("libav").setLevel(logging.ERROR)

    output_dir = LEROBOT_ROOT / OUTPUT_REPO_ID
    if output_dir.exists():
        LOGGER.error("output already exists: %s", output_dir)
        return 3

    datasets = []
    total_eps = 0
    total_frames = 0
    LOGGER.info("=== source datasets ===")
    for repo in SOURCES:
        root = LEROBOT_ROOT / repo
        if not root.exists():
            LOGGER.error("missing: %s", root)
            return 2
        ds = LeRobotDataset(repo, root=root)
        LOGGER.info(
            "  %-40s  %d ep / %d frames",
            repo,
            ds.meta.total_episodes,
            ds.meta.total_frames,
        )
        datasets.append(ds)
        total_eps += ds.meta.total_episodes
        total_frames += ds.meta.total_frames
    LOGGER.info("=== total ===  %d ep / %d frames", total_eps, total_frames)
    LOGGER.info("output : %s", OUTPUT_REPO_ID)

    if args.dry_run:
        LOGGER.info("dry-run: not merging")
        return 0

    LOGGER.info("merging...")
    merged = merge_datasets(datasets, output_repo_id=OUTPUT_REPO_ID, output_dir=output_dir)
    LOGGER.info(
        "done. merged: %d ep / %d frames",
        merged.meta.total_episodes,
        merged.meta.total_frames,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
