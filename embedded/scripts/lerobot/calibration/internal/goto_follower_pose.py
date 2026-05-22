#!/usr/bin/env python
"""Move one SO follower arm to a saved pose, optionally holding it there."""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parents[4]
DEFAULT_CALIBRATION_DIR = ROOT_DIR / "calibration" / "lerobot" / "shared"
os.environ.setdefault("HF_LEROBOT_CALIBRATION", str(DEFAULT_CALIBRATION_DIR))

from lerobot.robots.so_follower import SOFollower
from lerobot.robots.so_follower.config_so_follower import SOFollowerRobotConfig
MOTOR_ID_HINTS = {
    1: "shoulder_pan",
    2: "shoulder_lift",
    3: "elbow_flex",
    4: "wrist_flex",
    5: "wrist_roll",
    6: "gripper",
}


def _motor_only(d: dict) -> dict[str, float]:
    return {k: float(v) for k, v in d.items() if k.endswith(".pos")}


def _strip_suffix(d: dict[str, float]) -> dict[str, float]:
    return {k.removesuffix(".pos"): v for k, v in d.items()}


def _smoothstep(t: float) -> float:
    return t * t * (3.0 - 2.0 * t)


def _lerp(a: dict[str, float], b: dict[str, float], t: float) -> dict[str, float]:
    return {k: a[k] + (b[k] - a[k]) * t for k in a}


def _largest_delta(a: dict[str, float], b: dict[str, float]) -> tuple[str, float]:
    common = sorted(set(a) & set(b))
    if not common:
        raise RuntimeError("비교할 공통 joint key가 없습니다.")
    key = max(common, key=lambda k: abs(a[k] - b[k]))
    return key, abs(a[key] - b[key])


def _print_motor_comm_hint(exc: Exception, port: str, robot_id: str) -> None:
    msg = str(exc)
    print(f"[goto_follower_pose][error] follower({robot_id}) 통신 실패: {msg}", file=sys.stderr)
    for motor_id, name in MOTOR_ID_HINTS.items():
        if f"id_={motor_id}" in msg or f"id {motor_id}" in msg:
            print(
                f"[goto_follower_pose][hint] id {motor_id}는 {name} 모터입니다. "
                "전원, daisy-chain 케이블, 모터 ID, 포트 점유 상태를 확인하세요.",
                file=sys.stderr,
            )
            break
    print(
        "[goto_follower_pose][hint] 진단 명령: "
        f"uv run python scripts/lerobot/diagnostics/check_motors.py --port {port} --label {robot_id}_follower",
        file=sys.stderr,
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pose", required=True, help="저장된 follower pose json 경로")
    parser.add_argument("--duration-s", type=float, default=None)
    parser.add_argument("--via", default=None, help="경유 자세 json (홈 경유용). --pose 이전에 먼저 이동")
    parser.add_argument("--via-duration-s", type=float, default=None, help="경유 자세 이동 시간(초)")
    parser.add_argument("--hold", action="store_true", help="이동 후 torque on 상태로 프로세스를 유지")
    parser.add_argument("--hold-refresh-s", type=float, default=1.0)
    parser.add_argument(
        "--keep-torque-on-exit",
        action="store_true",
        help="종료 시 torque를 끄지 않고 포트만 해제합니다.",
    )
    args = parser.parse_args()

    robot_port = os.environ.get("ROBOT_PORT")
    robot_id = os.environ.get("ROBOT_ID")
    if not robot_port or not robot_id:
        print("ROBOT_PORT/ROBOT_ID 가 필요합니다.", file=sys.stderr)
        return 2

    pose_path = Path(args.pose)
    if not pose_path.is_file():
        print(f"pose json 이 없습니다: {pose_path}", file=sys.stderr)
        return 2

    data = json.loads(pose_path.read_text())
    target = {f"{k}.pos": float(v) for k, v in data["pose"].items()}
    move_duration_s = float(args.duration_s if args.duration_s is not None else data.get("move_duration_s", 3.0))
    max_start_delta = float(os.environ.get("AUX_CAMERA_MAX_START_DELTA_DEG", "0") or 0)

    print(f"[goto_follower_pose] connecting follower({robot_id}) @ {robot_port}")
    follower = SOFollower(SOFollowerRobotConfig(port=robot_port, id=robot_id))
    if args.keep_torque_on_exit:
        follower.config.disable_torque_on_disconnect = False
    stop_requested = False

    def _request_stop(_signum, _frame):
        nonlocal stop_requested
        stop_requested = True

    signal.signal(signal.SIGTERM, _request_stop)
    signal.signal(signal.SIGINT, _request_stop)

    try:
        follower.connect(calibrate=False)
    except Exception as exc:  # noqa: BLE001
        _print_motor_comm_hint(exc, robot_port, robot_id)
        return 3
    def _move_segment(from_pose: dict, to_pose: dict, duration: float, label: str) -> int:
        """from_pose → to_pose 보간 이동. 실패 시 오류 코드 반환, 성공 시 0."""
        try:
            follower.bus.sync_write("Goal_Position", _strip_suffix(from_pose))
        except Exception as exc:
            _print_motor_comm_hint(exc, robot_port, robot_id)
            return 3
        time.sleep(0.1)
        steps = max(20, int(duration * 30))
        print(f"[goto_follower_pose] {label} ({duration:.1f}s)")
        for i in range(1, steps + 1):
            t = _smoothstep(i / steps)
            goal = _lerp(from_pose, to_pose, t)
            follower.bus.sync_write("Goal_Position", _strip_suffix(goal))
            time.sleep(duration / steps)
        print(f"[goto_follower_pose] {label} 완료")
        return 0

    try:
        start = _motor_only(follower.get_observation())
        if max_start_delta > 0:
            key, delta = _largest_delta(start, target)
            if delta > max_start_delta:
                print(
                    f"[goto_follower_pose][safety] 시작 자세 차이가 큽니다: {key} {delta:.1f}deg > {max_start_delta:.1f}deg",
                    file=sys.stderr,
                )
                return 3

        cur = start

        # ── 경유 자세 (via_home) ──────────────────────────────────────
        if args.via:
            via_path = Path(args.via)
            if not via_path.is_file():
                print(f"[goto_follower_pose] via json 없음: {via_path}", file=sys.stderr)
                return 2
            via_data = json.loads(via_path.read_text())
            via_target = {f"{k}.pos": float(v) for k, v in via_data["pose"].items()}
            via_dur = float(args.via_duration_s if args.via_duration_s is not None
                           else via_data.get("move_duration_s", 2.0))
            rc = _move_segment(cur, via_target, via_dur, "경유 자세 이동")
            if rc != 0:
                return rc
            cur = via_target  # 경유 자세가 다음 구간의 시작

        # ── 목표 자세 ─────────────────────────────────────────────────
        rc = _move_segment(cur, target, move_duration_s, "목표 자세 이동")
        if rc != 0:
            return rc
        print("[goto_follower_pose] 이동 완료")

        if args.hold:
            print("[goto_follower_pose] hold 시작. 종료하려면 Ctrl+C 또는 프로세스 종료.")
            while not stop_requested:
                follower.bus.sync_write("Goal_Position", _strip_suffix(target))
                time.sleep(max(0.1, args.hold_refresh_s))
    finally:
        # 모터 RAM의 Goal_Position 이 직전 명령 값으로 남으면, 다음 connect 시
        # configure() 가 torque 를 다시 켜는 순간 모터가 그 값으로 점프한다.
        # (docs/bug/lerobot/001_aux_camera_arm_snap_back.md)
        # 정상 종료 경로에서는 항상 Goal=Present 로 동기화한다.
        # 기본값은 토크를 끄지만, 보조 카메라 팔처럼 자세는 유지하고 포트만
        # 풀어야 하는 경우에는 --keep-torque-on-exit 로 토크를 유지한다.
        try:
            present = follower.bus.sync_read("Present_Position")
            follower.bus.sync_write("Goal_Position", present)
        except Exception as e:
            print(f"[goto_follower_pose] Goal=Present 동기화 실패: {e}", file=sys.stderr)
        if args.keep_torque_on_exit:
            print("[goto_follower_pose] torque 유지, port 해제")
        else:
            try:
                follower.bus.disable_torque()
            except Exception as e:
                print(f"[goto_follower_pose] torque off 실패: {e}", file=sys.stderr)
        follower.disconnect()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
