#!/usr/bin/env python
"""에피소드 사이 또는 세션 종료 시 양쪽 암을 각자의 rest 자세로 부드럽게 이동."""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
import time
from pathlib import Path

from lerobot.robots.so_follower import SOFollower
from lerobot.robots.so_follower.config_so_follower import SOFollowerRobotConfig
from lerobot.teleoperators.so_leader import SOLeader
from lerobot.teleoperators.so_leader.config_so_leader import SOLeaderTeleopConfig


GRIPPER_KEY = "gripper.pos"
ROOT_DIR = Path(__file__).resolve().parents[4]
DEFAULT_CALIBRATION_DIR = ROOT_DIR / "calibration" / "lerobot" / "shared"


class RestSafetyError(RuntimeError):
    pass


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return float(raw)


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return int(raw)


def _load_config(path: Path) -> dict:
    if not path.is_file():
        print(f"rest pose json 이 없습니다: {path}", file=sys.stderr)
        print("먼저 ./scripts/lerobot/13_capture_rest_pose.sh [--side <left|right>] leader|follower 를 실행하세요.", file=sys.stderr)
        sys.exit(2)
    return json.loads(path.read_text())


def _motor_only(d: dict) -> dict[str, float]:
    """observation/action 딕셔너리에서 `.pos` 로 끝나는 모터 엔트리만 추출."""
    return {k: float(v) for k, v in d.items() if k.endswith(".pos")}


def _strip_suffix(d: dict[str, float]) -> dict[str, float]:
    """bus.sync_write 에 넘기기 위해 `.pos` 접미사 제거."""
    return {k.removesuffix(".pos"): v for k, v in d.items()}


def _lerp(a: dict[str, float], b: dict[str, float], t: float) -> dict[str, float]:
    return {k: a[k] + (b[k] - a[k]) * t for k in a}


def _smoothstep(t: float) -> float:
    return t * t * (3.0 - 2.0 * t)


def _make_joint_offsets(base: dict[str, float], jitter_deg: float, rng: random.Random) -> dict[str, float]:
    offsets: dict[str, float] = {}
    for k in base:
        if k == GRIPPER_KEY:
            offsets[k] = 0.0
            continue
        offsets[k] = rng.uniform(-jitter_deg, jitter_deg)
    return offsets


def _apply_offsets(base: dict[str, float], offsets: dict[str, float]) -> dict[str, float]:
    return {k: base[k] + offsets.get(k, 0.0) for k in base}


def _largest_delta(a: dict[str, float], b: dict[str, float]) -> tuple[str, float]:
    common_keys = sorted(set(a) & set(b))
    if not common_keys:
        raise RestSafetyError("비교할 공통 joint key가 없습니다.")
    key = max(common_keys, key=lambda k: abs(a[k] - b[k]))
    return key, abs(a[key] - b[key])


def _assert_max_delta(label: str, actual: dict[str, float], target: dict[str, float], limit_deg: float) -> None:
    key, delta = _largest_delta(actual, target)
    if delta > limit_deg:
        raise RestSafetyError(
            f"{label} 이동량이 너무 큽니다: {key} {delta:.1f}deg > limit {limit_deg:.1f}deg"
        )


def _emergency_stop(leader: SOLeader, follower: SOFollower, reason: str) -> None:
    print(f"[goto_rest][safety] {reason}", file=sys.stderr)
    for name, device in (("leader", leader), ("follower", follower)):
        try:
            device.bus.disable_torque()
            print(f"[goto_rest][safety] {name} torque off", file=sys.stderr)
        except Exception as e:
            print(f"[goto_rest][safety] {name} torque off 실패: {e}", file=sys.stderr)


def _check_following(
    leader: SOLeader,
    follower: SOFollower,
    leader_goal: dict[str, float],
    follower_goal: dict[str, float],
    limit_deg: float,
) -> None:
    leader_now = _motor_only(leader.get_action())
    follower_now = _motor_only(follower.get_observation())
    leader_key, leader_delta = _largest_delta(leader_now, leader_goal)
    follower_key, follower_delta = _largest_delta(follower_now, follower_goal)
    if leader_delta > limit_deg or follower_delta > limit_deg:
        details = (
            f"명령 추종 오차 초과: "
            f"leader {leader_key}={leader_delta:.1f}deg, "
            f"follower {follower_key}={follower_delta:.1f}deg, "
            f"limit={limit_deg:.1f}deg"
        )
        _emergency_stop(leader, follower, details)
        raise RestSafetyError(details)


def _wiggle(
    leader: SOLeader,
    follower: SOFollower,
    leader_start: dict[str, float],
    follower_start: dict[str, float],
    amplitude_deg: float,
    duration_s: float,
    cycles: int,
    safety_enabled: bool,
    max_following_error_deg: float,
    check_every_steps: int,
) -> None:
    if amplitude_deg <= 0 or duration_s <= 0 or cycles <= 0:
        return

    steps = max(10, int(duration_s * 30))
    for i in range(steps + 1):
        phase = 2 * math.pi * cycles * (i / steps)
        delta = amplitude_deg * math.sin(phase)

        leader_goal = dict(leader_start)
        follower_goal = dict(follower_start)
        leader_goal["wrist_roll.pos"] = leader_start["wrist_roll.pos"] + delta
        follower_goal["wrist_roll.pos"] = follower_start["wrist_roll.pos"] + delta

        leader.bus.sync_write("Goal_Position", _strip_suffix(leader_goal))
        follower.bus.sync_write("Goal_Position", _strip_suffix(follower_goal))
        time.sleep(duration_s / steps)
        if safety_enabled and (i % check_every_steps == 0 or i == steps):
            _check_following(leader, follower, leader_goal, follower_goal, max_following_error_deg)


def _interp_move(
    leader: SOLeader,
    follower: SOFollower,
    leader_start: dict[str, float],
    follower_start: dict[str, float],
    leader_target: dict[str, float],
    follower_target: dict[str, float],
    duration_s: float,
    safety_enabled: bool,
    max_following_error_deg: float,
    check_every_steps: int,
) -> None:
    steps = max(30, int(duration_s * 30))  # 30 Hz + ease-in-out
    for i in range(1, steps + 1):
        t = _smoothstep(i / steps)
        leader_goal = _lerp(leader_start, leader_target, t)
        follower_goal = _lerp(follower_start, follower_target, t)
        leader.bus.sync_write("Goal_Position", _strip_suffix(leader_goal))
        follower.bus.sync_write("Goal_Position", _strip_suffix(follower_goal))
        time.sleep(duration_s / steps)
        if safety_enabled and (i % check_every_steps == 0 or i == steps):
            _check_following(leader, follower, leader_goal, follower_goal, max_following_error_deg)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["prep", "park"], required=True)
    parser.add_argument("--leader-rest-pose", required=True, help="leader_rest_pose.json 경로")
    parser.add_argument("--follower-rest-pose", required=True, help="follower_rest_pose.json 경로")
    parser.add_argument("--seed", type=int, default=None)
    args = parser.parse_args()

    robot_port = os.environ.get("ROBOT_PORT")
    robot_id = os.environ.get("ROBOT_ID")
    teleop_port = os.environ.get("TELEOP_PORT")
    teleop_id = os.environ.get("TELEOP_ID")
    if not all([robot_port, robot_id, teleop_port, teleop_id]):
        print("ROBOT_PORT/ROBOT_ID/TELEOP_PORT/TELEOP_ID 가 필요합니다.", file=sys.stderr)
        return 2

    os.environ.setdefault("HF_LEROBOT_CALIBRATION", str(DEFAULT_CALIBRATION_DIR))

    leader_cfg = _load_config(Path(args.leader_rest_pose))
    follower_cfg = _load_config(Path(args.follower_rest_pose))
    leader_base_target: dict[str, float] = {k: float(v) for k, v in leader_cfg["pose"].items()}
    follower_base_target: dict[str, float] = {k: float(v) for k, v in follower_cfg["pose"].items()}

    jitter_deg = float(follower_cfg.get("jitter_deg", leader_cfg.get("jitter_deg", 0.0))) if args.mode == "prep" else 0.0
    wiggle_amp = float(leader_cfg.get("wiggle_amplitude_deg", 5.0))
    wiggle_dur = float(leader_cfg.get("wiggle_duration_s", 2.0))
    wiggle_cyc = int(leader_cfg.get("wiggle_cycles", 2))
    move_dur = float(leader_cfg.get("move_duration_s", 3.0))
    settle = float(leader_cfg.get("settle_wait_s", 1.0))
    safety_enabled = _env_bool("REST_SAFETY_ENABLED", True)
    max_start_delta_deg = _env_float("REST_MAX_START_DELTA_DEG", 0.0)
    max_following_error_deg = _env_float("REST_MAX_FOLLOWING_ERROR_DEG", 35.0)
    check_every_steps = max(1, _env_int("REST_CHECK_EVERY_STEPS", 5))

    rng = random.Random(args.seed)
    if jitter_deg > 0:
        offsets = _make_joint_offsets(follower_base_target, jitter_deg, rng)
        leader_target = _apply_offsets(leader_base_target, offsets)
        follower_target = _apply_offsets(follower_base_target, offsets)
        print(f"[goto_rest] mode=prep jitter=±{jitter_deg}°, offsets:")
        for k, v in offsets.items():
            print(f"  {k}: {v:+.2f}")
    else:
        leader_target = leader_base_target
        follower_target = follower_base_target
        print(f"[goto_rest] mode={args.mode} jitter=0 (fixed)")

    print(f"[goto_rest] connecting leader({teleop_id}) / follower({robot_id})")
    leader = SOLeader(SOLeaderTeleopConfig(port=teleop_port, id=teleop_id))
    # cameras 는 비워서 lerobot-record 와 카메라 충돌 회피
    follower = SOFollower(SOFollowerRobotConfig(port=robot_port, id=robot_id))

    leader.connect(calibrate=False)
    follower.connect(calibrate=False)

    try:
        leader_start = _motor_only(leader.get_action())
        follower_start = _motor_only(follower.get_observation())

        if safety_enabled:
            if max_start_delta_deg > 0:
                _assert_max_delta("leader rest", leader_start, leader_target, max_start_delta_deg)
                _assert_max_delta("follower rest", follower_start, follower_target, max_start_delta_deg)
                start_delta_msg = f"max_start_delta={max_start_delta_deg:.1f}deg "
            else:
                start_delta_msg = "max_start_delta=disabled "
            print(
                "[goto_rest][safety] enabled "
                f"{start_delta_msg}"
                f"max_following_error={max_following_error_deg:.1f}deg"
            )

        # Leader torque 임시 ON (rest 로 능동 구동)
        leader.bus.enable_torque()

        # Torque 직후 현재 자세를 goal 로 한 번 써서 급격한 스냅을 줄임.
        leader.bus.sync_write("Goal_Position", _strip_suffix(leader_start))
        follower.bus.sync_write("Goal_Position", _strip_suffix(follower_start))
        time.sleep(0.2)

        print("[goto_rest] ⚠ 손을 떼세요. 2초 뒤 이동을 시작합니다.")
        _wiggle(
            leader,
            follower,
            leader_start,
            follower_start,
            wiggle_amp,
            wiggle_dur,
            wiggle_cyc,
            safety_enabled,
            max_following_error_deg,
            check_every_steps,
        )
        time.sleep(settle)

        # Wiggle 로 약간 이동했을 수 있으니 현재 위치 다시 읽어 보간 시작점으로
        leader_now = _motor_only(leader.get_action())
        follower_now = _motor_only(follower.get_observation())

        print(f"[goto_rest] 이동 시작 ({move_dur}s)")
        _interp_move(
            leader,
            follower,
            leader_now,
            follower_now,
            leader_target,
            follower_target,
            move_dur,
            safety_enabled,
            max_following_error_deg,
            check_every_steps,
        )
        print("[goto_rest] 이동 완료")
    except RestSafetyError as e:
        print(f"[goto_rest][safety] 중단: {e}", file=sys.stderr)
        return 3
    finally:
        try:
            leader.bus.disable_torque()
        except Exception as e:
            print(f"[goto_rest] leader torque off 실패: {e}", file=sys.stderr)
        leader.disconnect()
        follower.disconnect()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
