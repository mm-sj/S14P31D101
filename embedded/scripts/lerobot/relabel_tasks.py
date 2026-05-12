"""task 라벨 통일 스크립트.

폴더명에서 suffix _o1 빼는 패턴 + 잘못 입력된 라벨 교정.

대상:
- buds_left_fix_o1     : fix_key_left → buds_left_fix
- card_left_o1         : clear_key_left → card_left
- key_left_o1          : pick_key_left → key_left
- buds_left_detecting_o1 : buds_left_detecting_o1 → buds_left_detecting
- card_left_detecting_o1 : card_left_detecting_o1 → card_left_detecting

합성본 (episode 별 task 라벨 매핑):
- desk_clear_left_a1   : 위 매핑 따라 4개 라벨 변경, desk_clear_buds_left 는 유지
- buds_left_o1_plus_fix: 위 매핑 따라 2개 라벨 변경, desk_clear_buds_left 는 유지

사용법:
    python relabel_tasks.py [--dry-run]
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from lerobot.datasets.lerobot_dataset import LeRobotDataset
from lerobot.datasets.dataset_tools import modify_tasks

LOGGER = logging.getLogger("relabel")

LEROBOT_ROOT = Path.home() / ".cache" / "huggingface" / "lerobot"

# 단일 task 데이터셋: dataset_repo_id -> 새 task 라벨
# Codex 권장 (canonical naming convention): 행동만 표현하는 label
SINGLE_TASK: dict[str, str] = {
    # buds 시리즈
    "ssafy-d101/buds_left_o1":              "pick_buds_left",   # 전 no_wrist_right (2cam)
    "ssafy-d101/buds_left_fix_o1":          "pick_buds_left",
    "ssafy-d101/buds_left_fix_o2_no_ep7":   "pick_buds_left",   # ep 7 제거된 새 본
    "ssafy-d101/buds_left_fix_o3":          "pick_buds_left",
    "ssafy-d101/buds_left_detecting_o1":    "pick_buds_left",
    # card 시리즈
    "ssafy-d101/card_left_o1":              "pick_card_left",
    "ssafy-d101/card_left_fix_o1":          "pick_card_left",
    "ssafy-d101/card_left_detecting_o1":    "pick_card_left",
    # key 시리즈
    "ssafy-d101/key_left_o1":               "pick_key_left",
}

# 합성본 (기존 a1, plus_fix) 은 이번 작업에서 다시 합성 안 함 — 비워둠.
# 필요 시 별도로 episode_tasks 매핑으로 갱신.
REMAP: dict[str, str] = {}
MULTI_TASK_DATASETS: list[str] = []


def relabel_single(repo_id: str, new_task: str, dry_run: bool) -> None:
    root = LEROBOT_ROOT / repo_id
    if not root.exists():
        LOGGER.warning("skip (missing): %s", repo_id)
        return
    ds = LeRobotDataset(repo_id, root=root)
    old = list(ds.meta.tasks.index) if hasattr(ds.meta, "tasks") else []
    LOGGER.info("[%s]  current tasks=%s  -> '%s'", repo_id, old, new_task)
    if dry_run:
        return
    modify_tasks(ds, new_task=new_task)
    LOGGER.info("  done.")


def relabel_multi(repo_id: str, remap: dict[str, str], dry_run: bool) -> None:
    root = LEROBOT_ROOT / repo_id
    if not root.exists():
        LOGGER.warning("skip (missing): %s", repo_id)
        return
    ds = LeRobotDataset(repo_id, root=root)
    if ds.meta.episodes is None:
        from lerobot.datasets.utils import load_episodes
        ds.meta.episodes = load_episodes(ds.root)
    episode_tasks: dict[int, str] = {}
    seen_originals: dict[str, int] = {}
    for ep_idx in range(ds.meta.total_episodes):
        original = ds.meta.episodes[ep_idx]["tasks"][0]
        seen_originals[original] = seen_originals.get(original, 0) + 1
        new = remap.get(original, original)  # 매핑 없으면 그대로
        episode_tasks[ep_idx] = new
    LOGGER.info("[%s]  ep count by original task: %s", repo_id, seen_originals)
    LOGGER.info("  remap result: %s",
                {k: remap.get(k, k) for k in seen_originals})
    if dry_run:
        return
    modify_tasks(ds, episode_tasks=episode_tasks)
    LOGGER.info("  done.")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--dry-run", action="store_true", help="show changes without applying")
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        datefmt="%H:%M:%S")
    logging.getLogger("libav").setLevel(logging.ERROR)

    LOGGER.info("=== single-task datasets ===")
    for repo, new in SINGLE_TASK.items():
        relabel_single(repo, new, args.dry_run)

    LOGGER.info("\n=== multi-task datasets (composite) ===")
    for repo in MULTI_TASK_DATASETS:
        relabel_multi(repo, REMAP, args.dry_run)

    return 0


if __name__ == "__main__":
    sys.exit(main())
