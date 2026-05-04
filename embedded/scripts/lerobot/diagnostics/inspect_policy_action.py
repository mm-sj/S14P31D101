#!/usr/bin/env python3
"""Offline probe for LeRobot policy actions on recorded dataset frames."""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import torch
from lerobot.configs.policies import PreTrainedConfig
from lerobot.datasets.lerobot_dataset import LeRobotDataset
from lerobot.policies.factory import make_policy, make_pre_post_processors
from lerobot.processor.rename_processor import rename_stats


def _to_numpy(value) -> np.ndarray:
    if isinstance(value, torch.Tensor):
        return value.detach().cpu().numpy()
    return np.asarray(value)


def _fmt(values: np.ndarray) -> str:
    return "[" + ", ".join(f"{v:7.2f}" for v in values.reshape(-1)) + "]"


def _sample_index_for_episode_frame(dataset: LeRobotDataset, episode: int, frame: int) -> int:
    hf_dataset = dataset.hf_dataset
    episode_indices = np.asarray(hf_dataset["episode_index"])
    frame_indices = np.asarray(hf_dataset["frame_index"])
    matches = np.nonzero((episode_indices == episode) & (frame_indices == frame))[0]
    if len(matches) == 0:
        raise ValueError(f"episode={episode} frame={frame} not found")
    return int(matches[0])


def _collect_episode_window(
    dataset: LeRobotDataset,
    episode: int,
    start_frame: int,
    count: int,
) -> tuple[np.ndarray, np.ndarray]:
    hf_dataset = dataset.hf_dataset
    episode_indices = np.asarray(hf_dataset["episode_index"])
    frame_indices = np.asarray(hf_dataset["frame_index"])
    matches = np.nonzero((episode_indices == episode) & (frame_indices >= start_frame))[0]
    matches = matches[np.argsort(frame_indices[matches])][:count]
    states = []
    actions = []
    for idx in matches:
        sample = dataset[int(idx)]
        states.append(_to_numpy(sample["observation.state"]))
        actions.append(_to_numpy(sample["action"]))
    return np.stack(states), np.stack(actions)


def _policy_action_chunk(
    dataset: LeRobotDataset,
    sample: dict,
    policy_path: str,
    task: str,
    robot_type: str,
) -> np.ndarray:
    cfg = PreTrainedConfig.from_pretrained(policy_path)
    cfg.pretrained_path = policy_path
    cfg.device = "cpu"

    policy = make_policy(cfg, ds_meta=dataset.meta)
    preprocessor, postprocessor = make_pre_post_processors(
        policy_cfg=cfg,
        pretrained_path=policy_path,
        dataset_stats=rename_stats(dataset.meta.stats, {}),
        preprocessor_overrides={
            "device_processor": {"device": torch.device("cpu")},
            "rename_observations_processor": {"rename_map": {}},
        },
    )

    observation = {
        key: value.unsqueeze(0)
        for key, value in sample.items()
        if key.startswith("observation.") and isinstance(value, torch.Tensor)
    }
    observation["task"] = task
    observation["robot_type"] = robot_type
    observation = preprocessor(observation)

    actions = []
    steps = int(getattr(policy.config, "n_action_steps", 1))
    for step in range(steps):
        # ACT non-temporal ensemble only needs the observation on the first step.
        action = policy.select_action(observation if step == 0 else {})
        action = postprocessor(action)
        actions.append(_to_numpy(action).reshape(-1))
    return np.stack(actions)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset-repo", required=True)
    parser.add_argument("--dataset-root", required=True)
    parser.add_argument("--policy-path", required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--robot-type", default="so_follower")
    parser.add_argument("--episode", type=int, default=0)
    parser.add_argument("--frame", type=int, default=0)
    parser.add_argument("--window", type=int, default=50)
    args = parser.parse_args()

    dataset = LeRobotDataset(repo_id=args.dataset_repo, root=args.dataset_root)
    sample_index = _sample_index_for_episode_frame(dataset, args.episode, args.frame)
    sample = dataset[sample_index]
    states, gt_actions = _collect_episode_window(dataset, args.episode, args.frame, args.window)
    pred_actions = _policy_action_chunk(dataset, sample, args.policy_path, args.task, args.robot_type)
    pred_actions = pred_actions[: len(gt_actions)]

    state0 = _to_numpy(sample["observation.state"])
    action0 = _to_numpy(sample["action"])
    print(f"dataset: {args.dataset_repo}")
    print(f"root: {Path(args.dataset_root)}")
    print(f"policy: {args.policy_path}")
    print(f"episode/frame: {args.episode}/{args.frame} sample_index={sample_index}")
    print(f"dataset fps: {dataset.fps}")
    print(f"window frames: {len(gt_actions)}")
    print()
    print(f"state[0]:       {_fmt(state0)}")
    print(f"gt action[0]:   {_fmt(action0)}")
    print(f"pred action[0]: {_fmt(pred_actions[0])}")
    print(f"pred action[-1]:{_fmt(pred_actions[-1])}")
    print()
    print(f"gt span:        {_fmt(gt_actions.max(axis=0) - gt_actions.min(axis=0))}")
    print(f"pred span:      {_fmt(pred_actions.max(axis=0) - pred_actions.min(axis=0))}")
    print(f"state span:     {_fmt(states.max(axis=0) - states.min(axis=0))}")
    print(f"abs mae pred-gt:{_fmt(np.abs(pred_actions - gt_actions[: len(pred_actions)]).mean(axis=0))}")


if __name__ == "__main__":
    main()
