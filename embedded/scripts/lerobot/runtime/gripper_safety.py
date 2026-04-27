#!/usr/bin/env python3
"""Runtime gripper safety guard shared by teleop and record wrappers."""

from __future__ import annotations

import os
import sys
import time
from typing import Any

from lerobot.robots.so_follower.so_follower import SOFollower


_PATCHED = False
_LAST_WARN_TS_BY_ROBOT: dict[int, float] = {}
_TORQUE_LIMIT_APPLIED_BY_ROBOT: dict[int, int] = {}


def _env_flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "n", "off", ""}


def _load_percent(raw_load: int) -> float:
    # Feetech load is already decoded by LeRobot as signed 0.1% units.
    return abs(int(raw_load)) / 10.0


def _warn(robot: SOFollower, message: str) -> None:
    interval_s = float(os.environ.get("SO101_GRIPPER_GUARD_WARN_INTERVAL_S", "1.0"))
    now = time.monotonic()
    key = id(robot)
    if now - _LAST_WARN_TS_BY_ROBOT.get(key, 0.0) < interval_s:
        return
    _LAST_WARN_TS_BY_ROBOT[key] = now
    print(f"[gripper-guard] {message}", file=sys.stderr)


def _apply_torque_limit(robot: SOFollower) -> None:
    if not _env_flag("SO101_GRIPPER_TORQUE_LIMIT_ENABLE", True):
        return

    raw_limit = os.environ.get("SO101_GRIPPER_TORQUE_LIMIT", "").strip()
    if not raw_limit:
        return

    limit = int(raw_limit)
    if not 0 <= limit <= 1000:
        raise ValueError("SO101_GRIPPER_TORQUE_LIMIT must be in 0..1000")

    key = id(robot)
    if _TORQUE_LIMIT_APPLIED_BY_ROBOT.get(key) == limit:
        return

    retry = int(os.environ.get("SO101_GRIPPER_TORQUE_LIMIT_RETRY", "2"))
    required = _env_flag("SO101_GRIPPER_TORQUE_LIMIT_REQUIRED", True)
    try:
        robot.bus.write("Torque_Limit", "gripper", limit, normalize=False, num_retry=retry)
        applied = int(robot.bus.read("Torque_Limit", "gripper", normalize=False, num_retry=retry))
    except Exception as exc:  # noqa: BLE001
        message = f"failed to apply Torque_Limit={limit}; {exc}"
        if required:
            raise RuntimeError(message) from exc
        _warn(robot, f"{message}; action passes through")
        return

    if applied != limit:
        message = f"Torque_Limit read-back mismatch: wrote={limit}, read={applied}"
        if required:
            raise RuntimeError(message)
        _warn(robot, f"{message}; action passes through")
        return

    _TORQUE_LIMIT_APPLIED_BY_ROBOT[key] = limit
    _warn(robot, f"Torque_Limit applied to gripper: {limit}/1000")


def _is_closing_command(goal: float, present: float, close_direction: str, deadband: float) -> bool:
    if close_direction == "increase":
        return goal > present + deadband
    if close_direction == "decrease":
        return goal < present - deadband
    raise ValueError("SO101_GRIPPER_CLOSE_DIRECTION must be 'increase' or 'decrease'")


def _apply_position_limit(goal: float, close_direction: str) -> float:
    raw_limit = os.environ.get("SO101_GRIPPER_MAX_CLOSE_POSITION", "").strip()
    if not raw_limit:
        return goal

    limit = float(raw_limit)
    if close_direction == "increase":
        return min(goal, limit)
    return max(goal, limit)


def apply_gripper_safety_patch() -> None:
    global _PATCHED
    if _PATCHED:
        return
    _PATCHED = True

    original_send_action = SOFollower.send_action

    def patched_send_action(self: SOFollower, action: dict[str, Any]) -> dict[str, Any]:
        if not _env_flag("SO101_GRIPPER_GUARD_ENABLE", True):
            return original_send_action(self, action)

        gripper_key = "gripper.pos"
        if gripper_key not in action:
            return original_send_action(self, action)

        _apply_torque_limit(self)

        close_direction = os.environ.get("SO101_GRIPPER_CLOSE_DIRECTION", "increase").strip().lower()
        deadband = float(os.environ.get("SO101_GRIPPER_GUARD_DEADBAND", "0.5"))
        load_limit_pct = float(os.environ.get("SO101_GRIPPER_GUARD_LOAD_PCT", "45"))
        retry = int(os.environ.get("SO101_GRIPPER_GUARD_RETRY", "1"))

        guarded_action = dict(action)
        original_goal = float(guarded_action[gripper_key])
        limited_goal = _apply_position_limit(original_goal, close_direction)
        if limited_goal != original_goal:
            guarded_action[gripper_key] = limited_goal
            _warn(
                self,
                f"position limit: goal {original_goal:.1f} -> {limited_goal:.1f} "
                f"(close_direction={close_direction})",
            )

        if not _env_flag("SO101_GRIPPER_LOAD_GUARD_ENABLE", False):
            return original_send_action(self, guarded_action)

        try:
            present = float(self.bus.read("Present_Position", "gripper", normalize=True, num_retry=retry))
            raw_load = int(self.bus.read("Present_Load", "gripper", normalize=False, num_retry=retry))
        except Exception as exc:  # noqa: BLE001
            _warn(self, f"failed to read gripper state; action passes through ({exc})")
            return original_send_action(self, guarded_action)

        load_pct = _load_percent(raw_load)
        goal = float(guarded_action[gripper_key])
        if load_pct >= load_limit_pct and _is_closing_command(goal, present, close_direction, deadband):
            guarded_action[gripper_key] = present
            _warn(
                self,
                f"load {load_pct:.0f}% >= {load_limit_pct:.0f}%; "
                f"blocking further close goal={goal:.1f}, hold={present:.1f}",
            )

        return original_send_action(self, guarded_action)

    SOFollower.send_action = patched_send_action
