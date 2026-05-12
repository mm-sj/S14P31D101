"""특정 episode 를 데이터셋에서 제거하는 도구.

LeRobot 표준 delete_episodes 함수를 사용. 원본은 그대로 두고
새 데이터셋을 별도 경로에 생성한다.

사용법:
    python delete_episode.py <repo_id> <ep_idx>[,<ep_idx>...] [--new-repo-id <id>]

예:
    python delete_episode.py ssafy-d101/buds_left_fix_o2 7
    python delete_episode.py ssafy-d101/buds_left_fix_o2 7,9 --new-repo-id ssafy-d101/buds_left_fix_o2_clean
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from lerobot.datasets.lerobot_dataset import LeRobotDataset
from lerobot.datasets.dataset_tools import delete_episodes

LOGGER = logging.getLogger("delete_ep")
LEROBOT_ROOT = Path.home() / ".cache" / "huggingface" / "lerobot"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("repo_id", help="e.g. ssafy-d101/buds_left_fix_o2")
    p.add_argument("episodes", help="comma-separated ep indices to delete, e.g. 7 or 7,9")
    p.add_argument("--new-repo-id", default=None,
                   help="output repo_id; default = <repo_id>_no_ep<N>")
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        datefmt="%H:%M:%S")
    logging.getLogger("libav").setLevel(logging.ERROR)

    ep_indices = [int(x) for x in args.episodes.split(",")]
    src_root = LEROBOT_ROOT / args.repo_id
    if not src_root.exists():
        LOGGER.error("source not found: %s", src_root)
        return 2

    new_repo = args.new_repo_id or f"{args.repo_id}_no_ep{'_'.join(map(str, ep_indices))}"
    out_root = LEROBOT_ROOT / new_repo
    if out_root.exists():
        LOGGER.error("output already exists: %s (remove it first or use --new-repo-id)", out_root)
        return 3

    LOGGER.info("source : %s", src_root)
    LOGGER.info("delete : %s", ep_indices)
    LOGGER.info("output : %s", out_root)

    ds = LeRobotDataset(args.repo_id, root=src_root)
    LOGGER.info("source has %d episodes, %d frames",
                ds.meta.total_episodes, ds.meta.total_frames)

    new_ds = delete_episodes(
        ds,
        episode_indices=ep_indices,
        output_dir=out_root,
        repo_id=new_repo,
    )

    LOGGER.info("done. new dataset: %d episodes, %d frames",
                new_ds.meta.total_episodes, new_ds.meta.total_frames)
    return 0


if __name__ == "__main__":
    sys.exit(main())
