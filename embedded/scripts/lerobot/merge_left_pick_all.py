"""왼팔 pick 전 시리즈 (buds + card + key, base + fix + detecting) 합성.

ep 7 제거된 buds_left_fix_o2_no_ep7 사용. 2cam 통일.
출력: ssafy-d101/pick_buds_card_key_left__merged-base-fix-detecting__2cam__o1

사용법:
    python merge_left_pick_all.py [--dry-run]
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from lerobot.datasets.lerobot_dataset import LeRobotDataset
from lerobot.datasets.dataset_tools import merge_datasets

LOGGER = logging.getLogger("merge_left_pick")
LEROBOT_ROOT = Path.home() / ".cache" / "huggingface" / "lerobot"

OUTPUT_REPO_ID = "ssafy-d101/pick_buds_card_key_left__merged-base-fix-detecting__2cam__o1"

SOURCES: list[str] = [
    # buds
    "ssafy-d101/buds_left_o1",              # base   91 ep
    "ssafy-d101/buds_left_fix_o1",          # fix    20 ep
    "ssafy-d101/buds_left_fix_o2_no_ep7",   # fix    11 ep (ep7 제거)
    "ssafy-d101/buds_left_fix_o3",          # fix    20 ep
    "ssafy-d101/buds_left_detecting_o1",    # detect 20 ep
    # card
    "ssafy-d101/card_left_o1",              # base  100 ep
    "ssafy-d101/card_left_fix_o1",          # fix    20 ep
    "ssafy-d101/card_left_detecting_o1",    # detect 20 ep
    # key
    "ssafy-d101/key_left_o1",               # base   50 ep
]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        datefmt="%H:%M:%S")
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
        LOGGER.info("  %-50s  %d ep / %d frames / tasks=%s",
                    repo, ds.meta.total_episodes, ds.meta.total_frames,
                    list(ds.meta.tasks.index) if hasattr(ds.meta, "tasks") else "?")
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
    LOGGER.info("done. merged: %d ep / %d frames",
                merged.meta.total_episodes, merged.meta.total_frames)
    return 0


if __name__ == "__main__":
    sys.exit(main())
