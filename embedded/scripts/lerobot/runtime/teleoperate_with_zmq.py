#!/usr/bin/env python3

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

# lerobot-teleoperate 경로는 ZMQCameraConfig 를 import하지 않아 `type: zmq` 등록이 빠집니다.
# LeRobot 업그레이드 시 해당 import 경로가 바뀌면 이 래퍼도 같이 확인해야 합니다.
from lerobot.cameras.zmq.configuration_zmq import ZMQCameraConfig  # noqa: F401
from lerobot.motors.feetech import FeetechMotorsBus
from lerobot.robots.so_follower.config_so_follower import SOFollowerRobotConfig
from lerobot.robots.so_follower.so_follower import SOFollower
from lerobot.scripts.lerobot_teleoperate import main
from lerobot.teleoperators.so_leader.config_so_leader import SOLeaderTeleopConfig
from lerobot.teleoperators.so_leader.so_leader import SOLeader
from lerobot.utils.constants import HF_LEROBOT_CALIBRATION, ROBOTS, TELEOPERATORS


# Feetech 버스에서 "Incorrect status packet!" 같은 일시적 CRC/노이즈 에러가 나면
# LeRobot 기본값(num_retry=0)에서는 첫 실패에 바로 teleop loop 가 죽습니다.
# SO_FEETECH_DEFAULT_SYNC_RETRY 로 기본 재시도 횟수를 올려 transient 오류를 흡수합니다.
_DEFAULT_SYNC_RETRY = int(os.environ.get("SO_FEETECH_DEFAULT_SYNC_RETRY", "3"))
_SYNC_RETRY_SENTINEL = object()
_MOTOR_ORDER = (
    "shoulder_pan",
    "shoulder_lift",
    "elbow_flex",
    "wrist_flex",
    "wrist_roll",
    "gripper",
)


def _patch_feetech_sync_read_retry():
    original_sync_read = FeetechMotorsBus.sync_read

    def patched_sync_read(  # noqa: ANN001
        self,
        data_name,
        motors=None,
        *,
        normalize=True,
        num_retry=_SYNC_RETRY_SENTINEL,
    ):
        if num_retry is _SYNC_RETRY_SENTINEL:
            num_retry = _DEFAULT_SYNC_RETRY
        return original_sync_read(
            self, data_name, motors, normalize=normalize, num_retry=num_retry
        )

    FeetechMotorsBus.sync_read = patched_sync_read


_patch_feetech_sync_read_retry()


def _patch_noninteractive_calibration(cls):
    original_calibrate = cls.calibrate

    def patched_calibrate(self):  # noqa: ANN001
        if sys.stdin.isatty():
            return original_calibrate(self)

        if self.calibration:
            print(
                f"[info] non-interactive 실행이므로 calibration 프롬프트를 생략하고 "
                f"{self.id} calibration 파일을 모터에 다시 씁니다.",
                file=sys.stderr,
            )
            self.bus.write_calibration(self.calibration)
            return

        raise RuntimeError(
            f"{self.id} calibration mismatch/no file 상태인데 non-interactive 실행이라 "
            "프롬프트를 진행할 수 없습니다. 먼저 00_check_hw.sh 또는 40_calibrate_side.sh 로 "
            "calibration을 맞춘 뒤 다시 시도하세요."
        )

    cls.calibrate = patched_calibrate


_patch_noninteractive_calibration(SOLeader)
_patch_noninteractive_calibration(SOFollower)


def _env_flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "n", "off", ""}


def _arg_value(name: str) -> str | None:
    prefix = f"{name}="
    for arg in sys.argv[1:]:
        if arg.startswith(prefix):
            return arg[len(prefix) :]
    return None


def _resolve_calibration_dir(cli_value: str | None, kind: str) -> Path:
    if cli_value:
        return Path(cli_value).expanduser()
    base = Path(os.environ.get("HF_LEROBOT_CALIBRATION", str(HF_LEROBOT_CALIBRATION))).expanduser()
    if kind == "robot":
        return base / ROBOTS / SOFollower.name
    return base / TELEOPERATORS / SOLeader.name


def _load_calibration_json(path: Path) -> dict:
    with path.open() as f:
        return json.load(f)


def _calibration_errors(path: Path, *, min_span_raw: int) -> list[str]:
    if not path.is_file():
        return [f"missing calibration file: {path}"]

    try:
        data = _load_calibration_json(path)
    except Exception as exc:  # noqa: BLE001
        return [f"failed to read calibration file {path}: {exc}"]

    errors: list[str] = []
    for motor in _MOTOR_ORDER:
        motor_data = data.get(motor)
        if not isinstance(motor_data, dict):
            errors.append(f"{path}: missing motor '{motor}'")
            continue

        missing_keys = [key for key in ("id", "drive_mode", "homing_offset", "range_min", "range_max") if key not in motor_data]
        if missing_keys:
            errors.append(f"{path}: {motor} missing keys: {', '.join(missing_keys)}")
            continue

        range_min = int(motor_data["range_min"])
        range_max = int(motor_data["range_max"])
        if range_min >= range_max:
            errors.append(f"{path}: {motor} has invalid range ({range_min} >= {range_max})")
            continue

        if motor != "wrist_roll" and (range_max - range_min) < min_span_raw:
            errors.append(
                f"{path}: {motor} span too small ({range_min}..{range_max}, span={range_max - range_min})"
            )

    return errors


def _print_joint_diff_table(
    leader_action: dict[str, float],
    follower_obs: dict[str, float],
    *,
    threshold_deg: float,
    excluded_motors: set[str],
) -> list[tuple[str, float]]:
    mismatches: list[tuple[str, float]] = []
    print("[preflight] leader/follower joint diff")
    print("  motor            leader      follower       diff    note")

    for motor in _MOTOR_ORDER:
        key = f"{motor}.pos"
        leader_val = float(leader_action[key])
        follower_val = float(follower_obs[key])
        diff = abs(leader_val - follower_val)
        excluded = motor in excluded_motors
        note = "excluded" if excluded else ("over" if diff > threshold_deg else "ok")
        print(f"  {motor:<14} {leader_val:>8.2f} {follower_val:>12.2f} {diff:>9.2f}  {note}")
        if not excluded and diff > threshold_deg:
            mismatches.append((motor, diff))

    return mismatches


def _armed_prompt() -> None:
    if not _env_flag("SO101_TELEOP_ARMED", True):
        return
    if not sys.stdin.isatty():
        print("[preflight] non-interactive 실행이므로 armed prompt를 생략합니다.", file=sys.stderr)
        return
    input("[arm] follower가 아직 움직이지 않았습니다. ENTER 를 눌러 teleop를 시작하세요...")


def _build_leader() -> SOLeader:
    teleop_port = _arg_value("--teleop.port")
    teleop_id = _arg_value("--teleop.id")
    if not teleop_port or not teleop_id:
        raise RuntimeError("teleop preflight requires --teleop.port and --teleop.id")

    teleop_cfg = SOLeaderTeleopConfig(
        port=teleop_port,
        id=teleop_id,
        calibration_dir=_resolve_calibration_dir(_arg_value("--teleop.calibration_dir"), "teleop"),
    )
    return SOLeader(teleop_cfg)


def _build_follower() -> SOFollower:
    robot_port = _arg_value("--robot.port")
    robot_id = _arg_value("--robot.id")
    if not robot_port or not robot_id:
        raise RuntimeError("teleop preflight requires --robot.port and --robot.id")

    robot_cfg = SOFollowerRobotConfig(
        port=robot_port,
        id=robot_id,
        calibration_dir=_resolve_calibration_dir(_arg_value("--robot.calibration_dir"), "robot"),
        cameras={},
        use_degrees=True,
        max_relative_target=None,
    )
    return SOFollower(robot_cfg)


def _run_preflight() -> None:
    if not _env_flag("SO101_TELEOP_PREFLIGHT_ENABLE", True):
        return

    threshold_deg = float(os.environ.get("SO101_TELEOP_PREFLIGHT_THRESHOLD_DEG", "25"))
    min_span_raw = int(os.environ.get("SO101_CALIBRATION_MIN_SPAN_RAW", "50"))
    observe_only = _env_flag("SO101_TELEOP_PREFLIGHT_OBSERVE_ONLY", True)
    excluded_motors = {
        motor.strip()
        for motor in os.environ.get("SO101_TELEOP_PREFLIGHT_EXCLUDE_MOTORS", "gripper").split(",")
        if motor.strip()
    }

    leader = _build_leader()
    follower = _build_follower()

    calibration_errors = [
        * _calibration_errors(leader.calibration_fpath, min_span_raw=min_span_raw),
        * _calibration_errors(follower.calibration_fpath, min_span_raw=min_span_raw),
    ]
    if calibration_errors:
        joined = "\n".join(f"  - {err}" for err in calibration_errors)
        raise RuntimeError(
            "[preflight] calibration sanity check failed.\n"
            f"{joined}\n"
            "먼저 40_calibrate_side.sh 로 calibration 파일을 정상화한 뒤 다시 시도하세요."
        )

    print(
        "[preflight] checking calibration + current joint diff "
        f"(threshold={threshold_deg:.1f} deg, observe_only={'true' if observe_only else 'false'})"
    )

    try:
        leader.connect(calibrate=False)
        follower.connect(calibrate=False)
        leader_action = leader.get_action()
        follower_obs = follower.get_observation()
        mismatches = _print_joint_diff_table(
            leader_action,
            follower_obs,
            threshold_deg=threshold_deg,
            excluded_motors=excluded_motors,
        )
    finally:
        if leader.is_connected:
            leader.disconnect()
        if follower.is_connected:
            follower.disconnect()

    if mismatches:
        detail = ", ".join(f"{motor}={diff:.1f}" for motor, diff in mismatches)
        message = (
            "[preflight] leader/follower posture mismatch is large. "
            f"diffs: {detail}. threshold={threshold_deg:.1f} deg"
        )
        if observe_only:
            print(f"{message}  (observe-only mode: teleop continues)", file=sys.stderr)
        else:
            raise RuntimeError(
                f"{message}\n"
                "teleop를 차단했습니다. rest 자세/캘리브레이션을 다시 확인하세요."
            )


if __name__ == "__main__":
    _run_preflight()
    _armed_prompt()
    main()
