#!/usr/bin/env python3

from __future__ import annotations

import json
import logging
import os
import sys
import time
from pathlib import Path
from pprint import pformat

# lerobot-teleoperate 경로는 ZMQCameraConfig 를 import하지 않아 `type: zmq` 등록이 빠집니다.
# LeRobot 업그레이드 시 해당 import 경로가 바뀌면 이 래퍼도 같이 확인해야 합니다.
from lerobot.cameras.zmq.configuration_zmq import ZMQCameraConfig  # noqa: F401
from lerobot.motors.feetech import FeetechMotorsBus
from lerobot.robots.so_follower.config_so_follower import SOFollowerRobotConfig
from lerobot.robots.so_follower.so_follower import SOFollower
import lerobot.robots.so_follower.so_follower as so_follower_module
import lerobot.scripts.lerobot_teleoperate as teleoperate_module
from lerobot.teleoperators.so_leader.config_so_leader import SOLeaderTeleopConfig
from lerobot.teleoperators.so_leader.so_leader import SOLeader
from lerobot.utils.constants import HF_LEROBOT_CALIBRATION, ROBOTS, TELEOPERATORS

from gripper_safety import apply_gripper_safety_patch


apply_gripper_safety_patch()


def _apply_keep_torque_on_disconnect_patch() -> None:
    """Prevent torque from being disabled when the robot disconnects.

    Controlled by SO101_KEEP_TORQUE_ON_DISCONNECT (default: true).
    """
    raw = os.environ.get("SO101_KEEP_TORQUE_ON_DISCONNECT")
    if raw is not None and raw.strip().lower() in {"0", "false", "no", "n", "off", ""}:
        return

    original_connect = SOFollower.connect

    def patched_connect(self, calibrate: bool = True):
        # Set BEFORE connect so it's effective even if connect() crashes
        self.config.disable_torque_on_disconnect = False
        original_connect(self, calibrate=calibrate)

    SOFollower.connect = patched_connect


_apply_keep_torque_on_disconnect_patch()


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

_LAST_DIAG_TS_BY_FOLLOWER_ID: dict[int, float] = {}
_LAST_PEAK_SAMPLE_TS_BY_FOLLOWER_ID: dict[int, float] = {}
_LAST_PEAK_POSITION_BY_FOLLOWER_ID: dict[int, dict[str, tuple[float, int]]] = {}
_LAST_CLAMP_WARNING_TS = 0.0
_SUPPRESSED_CLAMP_WARNINGS = 0
_POSE_CAPTURE_DEFAULTS = {
    "jitter_deg": 0.0,
    "wiggle_amplitude_deg": 0.0,
    "wiggle_duration_s": 0.0,
    "wiggle_cycles": 0,
    "move_duration_s": 3.0,
    "settle_wait_s": 1.0,
}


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


def _patch_feetech_torque_retry():
    """Apply default retry AND Goal sync to enable_torque/disable_torque.

    Two problems are fixed:
    1. The Lock register write uses num_retry=0 by default — a single CRC
       noise error kills the process.
    2. When torque is re-enabled, the motor snaps to its last Goal_Position
       which may differ from the current position (arm jerks/"벌떡").
       We sync Goal_Position = Present_Position before enabling torque.
    """
    original_enable = FeetechMotorsBus.enable_torque
    original_disable = FeetechMotorsBus.disable_torque

    def patched_enable_torque(self, motors=None, num_retry=_SYNC_RETRY_SENTINEL):
        if num_retry is _SYNC_RETRY_SENTINEL:
            num_retry = _DEFAULT_SYNC_RETRY
        # Sync Goal = Present BEFORE enabling torque to prevent snap
        try:
            motor_list = self._get_motors_list(motors)
            present = self.sync_read("Present_Position", motor_list, normalize=False)
            self.sync_write("Goal_Position", present, normalize=False)
        except Exception:
            pass  # best effort — don't block enable if sync fails
        return original_enable(self, motors, num_retry=num_retry)

    def patched_disable_torque(self, motors=None, num_retry=_SYNC_RETRY_SENTINEL):
        if num_retry is _SYNC_RETRY_SENTINEL:
            num_retry = _DEFAULT_SYNC_RETRY
        return original_disable(self, motors, num_retry=num_retry)

    FeetechMotorsBus.enable_torque = patched_enable_torque
    FeetechMotorsBus.disable_torque = patched_disable_torque


_patch_feetech_torque_retry()


def _patch_safe_goal_position_warning_rate_limit():
    def patched_ensure_safe_goal_position(  # noqa: ANN001
        goal_present_pos,
        max_relative_target,
    ):
        global _LAST_CLAMP_WARNING_TS, _SUPPRESSED_CLAMP_WARNINGS

        if isinstance(max_relative_target, (float, int)):
            diff_cap = dict.fromkeys(goal_present_pos, float(max_relative_target))
        elif isinstance(max_relative_target, dict):
            if not set(goal_present_pos) == set(max_relative_target):
                raise ValueError("max_relative_target keys must match those of goal_present_pos.")
            diff_cap = max_relative_target
        else:
            raise TypeError(max_relative_target)

        warnings_dict = {}
        safe_goal_positions = {}
        for key, (goal_pos, present_pos) in goal_present_pos.items():
            diff = goal_pos - present_pos
            max_diff = diff_cap[key]
            safe_diff = min(diff, max_diff)
            safe_diff = max(safe_diff, -max_diff)
            safe_goal_pos = present_pos + safe_diff
            safe_goal_positions[key] = safe_goal_pos
            if abs(safe_goal_pos - goal_pos) > 1e-4:
                warnings_dict[key] = {
                    "original goal_pos": goal_pos,
                    "safe goal_pos": safe_goal_pos,
                }

        if warnings_dict and _env_flag("SO101_CLAMP_WARNING_ENABLE", True):
            interval_s = float(os.environ.get("SO101_CLAMP_WARNING_INTERVAL_S", "2.0"))
            now = time.monotonic()
            if now - _LAST_CLAMP_WARNING_TS >= interval_s:
                suffix = ""
                if _SUPPRESSED_CLAMP_WARNINGS:
                    suffix = f"\n(suppressed {_SUPPRESSED_CLAMP_WARNINGS} repeated clamp warnings)"
                    _SUPPRESSED_CLAMP_WARNINGS = 0
                logging.warning(
                    "Relative goal position magnitude had to be clamped to be safe.\n"
                    f"{pformat(warnings_dict, indent=4)}{suffix}"
                )
                _LAST_CLAMP_WARNING_TS = now
            else:
                _SUPPRESSED_CLAMP_WARNINGS += 1

        return safe_goal_positions

    so_follower_module.ensure_safe_goal_position = patched_ensure_safe_goal_position


_patch_safe_goal_position_warning_rate_limit()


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


def _load_percent(raw_load: int) -> tuple[int, float, str]:
    # LeRobot already decodes Feetech Present_Load sign-magnitude into a signed int.
    # Negative values indicate direction, and magnitude is reported in 0.1% units.
    magnitude = abs(int(raw_load))
    direction = "-" if raw_load < 0 else "+"
    return magnitude, magnitude / 10.0, direction


def _selected_diag_motors() -> list[str]:
    raw = os.environ.get("SO101_TELEOP_DIAG_MOTORS", "").strip()
    if not raw or raw.lower() == "all":
        return list(_MOTOR_ORDER)
    return [motor.strip() for motor in raw.split(",") if motor.strip()]


def _selected_peak_motors() -> list[str]:
    raw = os.environ.get("SO101_PEAK_LOAD_MOTORS", "").strip()
    if not raw:
        raw = os.environ.get("SO101_TELEOP_DIAG_MOTORS", "").strip()
    if not raw or raw.lower() == "all":
        return list(_MOTOR_ORDER)
    return [motor.strip() for motor in raw.split(",") if motor.strip()]


def _print_follower_motor_diag(follower: SOFollower) -> None:
    motors = _selected_diag_motors()
    interval_s = float(os.environ.get("SO101_TELEOP_DIAG_INTERVAL_S", "1.0"))
    load_warn_pct = float(os.environ.get("SO101_TELEOP_DIAG_LOAD_WARN_PCT", "60"))
    low_voltage_v = float(os.environ.get("SO101_TELEOP_DIAG_LOW_VOLTAGE", "9.5"))
    hot_temp_c = float(os.environ.get("SO101_TELEOP_DIAG_HOT_TEMP", "55"))
    retry = int(os.environ.get("SO101_TELEOP_DIAG_RETRY", "1"))

    now = time.monotonic()
    key = id(follower)
    last = _LAST_DIAG_TS_BY_FOLLOWER_ID.get(key, 0.0)
    if now - last < interval_s:
        return
    _LAST_DIAG_TS_BY_FOLLOWER_ID[key] = now

    try:
        positions = follower.bus.sync_read("Present_Position", motors, normalize=False, num_retry=retry)
        loads = follower.bus.sync_read("Present_Load", motors, normalize=False, num_retry=retry)
        voltages = follower.bus.sync_read("Present_Voltage", motors, normalize=False, num_retry=retry)
        temps = follower.bus.sync_read("Present_Temperature", motors, normalize=False, num_retry=retry)
        goals = follower.bus.sync_read("Goal_Position", motors, normalize=False, num_retry=retry)
    except Exception as exc:  # noqa: BLE001
        print(f"[motor-diag] read failed: {exc}", file=sys.stderr)
        return

    parts: list[str] = []
    warnings: list[str] = []
    for motor in motors:
        pos = int(positions[motor])
        goal = int(goals[motor])
        raw_load = int(loads[motor])
        _, load_pct, load_dir = _load_percent(raw_load)
        voltage_v = int(voltages[motor]) / 10.0
        temp_c = int(temps[motor])
        diff = goal - pos

        parts.append(
            f"{motor}:pos={pos} goal={goal} diff={diff:+d} "
            f"load={load_pct:.1f}%{load_dir}(raw={raw_load:+d}) "
            f"V={voltage_v:.1f} T={temp_c}C"
        )

        if load_pct >= load_warn_pct:
            warnings.append(f"{motor} load {load_pct:.0f}%")
        if voltage_v <= low_voltage_v:
            warnings.append(f"{motor} voltage {voltage_v:.1f}V")
        if temp_c >= hot_temp_c:
            warnings.append(f"{motor} temp {temp_c}C")
        if abs(diff) > 100 and load_pct >= load_warn_pct:
            warnings.append(f"{motor} commanded but loaded/stalled")

    suffix = f"  WARN: {', '.join(warnings)}" if warnings else ""
    print(f"[motor-diag] {' | '.join(parts)}{suffix}", file=sys.stderr, flush=True)


def _csv_escape(value: object) -> str:
    text = str(value)
    if any(ch in text for ch in (",", '"', "\n")):
        return '"' + text.replace('"', '""') + '"'
    return text


def _append_peak_load_rows(path: Path, rows: list[list[object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    needs_header = not path.exists() or path.stat().st_size == 0
    with path.open("a", encoding="utf-8") as f:
        if needs_header:
            f.write(
                "timestamp_s,robot_id,motor,present_position,goal_position,"
                "position_error,load_raw,load_pct,load_direction,"
                "velocity_raw_per_s,voltage_v,temperature_c\n"
            )
        for row in rows:
            f.write(",".join(_csv_escape(value) for value in row))
            f.write("\n")


def _record_peak_load_sample(follower: SOFollower) -> None:
    raw_path = os.environ.get("SO101_PEAK_LOAD_LOG_PATH", "").strip()
    if not raw_path:
        return

    interval_s = float(os.environ.get("SO101_PEAK_LOAD_INTERVAL_S", "0.2"))
    retry = int(os.environ.get("SO101_PEAK_LOAD_RETRY", "1"))
    motors = _selected_peak_motors()

    now = time.monotonic()
    key = id(follower)
    last_ts = _LAST_PEAK_SAMPLE_TS_BY_FOLLOWER_ID.get(key, 0.0)
    if now - last_ts < interval_s:
        return
    _LAST_PEAK_SAMPLE_TS_BY_FOLLOWER_ID[key] = now

    try:
        positions = follower.bus.sync_read("Present_Position", motors, normalize=False, num_retry=retry)
        loads = follower.bus.sync_read("Present_Load", motors, normalize=False, num_retry=retry)
        voltages = follower.bus.sync_read("Present_Voltage", motors, normalize=False, num_retry=retry)
        temps = follower.bus.sync_read("Present_Temperature", motors, normalize=False, num_retry=retry)
        goals = follower.bus.sync_read("Goal_Position", motors, normalize=False, num_retry=retry)
    except Exception as exc:  # noqa: BLE001
        print(f"[peak-load] sample skipped: {exc}", file=sys.stderr)
        return

    timestamp_s = time.time()
    prev_positions = _LAST_PEAK_POSITION_BY_FOLLOWER_ID.setdefault(key, {})
    rows: list[list[object]] = []
    for motor in motors:
        pos = int(positions[motor])
        goal = int(goals[motor])
        raw_load = int(loads[motor])
        _, load_pct, load_dir = _load_percent(raw_load)
        voltage_v = int(voltages[motor]) / 10.0
        temp_c = int(temps[motor])

        velocity = 0.0
        prev = prev_positions.get(motor)
        if prev is not None:
            prev_ts, prev_pos = prev
            dt = max(1e-6, timestamp_s - prev_ts)
            velocity = (pos - prev_pos) / dt
        prev_positions[motor] = (timestamp_s, pos)

        rows.append(
            [
                f"{timestamp_s:.6f}",
                getattr(follower, "id", ""),
                motor,
                pos,
                goal,
                goal - pos,
                raw_load,
                f"{load_pct:.3f}",
                load_dir,
                f"{velocity:.3f}",
                f"{voltage_v:.2f}",
                temp_c,
            ]
        )

    _append_peak_load_rows(Path(raw_path).expanduser(), rows)


def _patch_follower_motor_diag():
    original_get_observation = SOFollower.get_observation

    def patched_get_observation(self):  # noqa: ANN001
        observation = original_get_observation(self)
        _capture_follower_pose_on_trigger(observation)
        _record_peak_load_sample(self)
        if _env_flag("SO101_TELEOP_DIAG_ENABLE", False):
            _print_follower_motor_diag(self)
        return observation

    SOFollower.get_observation = patched_get_observation


_patch_follower_motor_diag()


def _pose_from_observation(obs: dict) -> dict[str, float]:
    return {k: round(float(v), 3) for k, v in obs.items() if k.endswith(".pos")}


def _capture_pose_path() -> Path | None:
    raw_path = os.environ.get("SO101_CAPTURE_FOLLOWER_POSE_ON_EXIT", "").strip()
    if not raw_path:
        return None

    path = Path(raw_path).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    return path


def _save_follower_pose(path: Path, obs: dict) -> None:
    pose = _pose_from_observation(obs)
    if not pose:
        raise RuntimeError("follower observation에 .pos joint 값이 없습니다.")

    if path.exists():
        data = json.loads(path.read_text())
    else:
        data = dict(_POSE_CAPTURE_DEFAULTS)
    data["pose"] = pose
    for key, value in _POSE_CAPTURE_DEFAULTS.items():
        data.setdefault(key, value)

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    print(f"\n[capture] follower pose saved: {path}", file=sys.stderr)
    for key, value in pose.items():
        print(f"  {key}: {value}", file=sys.stderr)


def _capture_follower_pose_on_trigger(obs: dict) -> None:
    path = _capture_pose_path()
    if path is None:
        return

    raw_trigger = os.environ.get("SO101_CAPTURE_FOLLOWER_POSE_TRIGGER", "").strip()
    if not raw_trigger:
        return
    trigger_path = Path(raw_trigger).expanduser()
    if not trigger_path.exists():
        return

    try:
        _save_follower_pose(path, obs)
        trigger_path.unlink(missing_ok=True)
        raw_done = os.environ.get("SO101_CAPTURE_FOLLOWER_POSE_DONE", "").strip()
        if raw_done:
            Path(raw_done).expanduser().write_text(str(path) + "\n")
    except Exception as exc:  # noqa: BLE001
        print(f"\n[capture] follower pose 저장 실패: {exc}", file=sys.stderr)


def _capture_follower_pose_if_requested(robot: object) -> None:
    path = _capture_pose_path()
    if path is None:
        return

    try:
        obs = robot.get_observation()  # type: ignore[attr-defined]
        _save_follower_pose(path, obs)
    except Exception as exc:  # noqa: BLE001
        print(f"\n[capture] follower pose 저장 실패: {exc}", file=sys.stderr)


def _patch_teleop_loop_pose_capture() -> None:
    original_teleop_loop = teleoperate_module.teleop_loop

    def patched_teleop_loop(*args, **kwargs):  # noqa: ANN002, ANN003
        robot = kwargs.get("robot")
        if robot is None and len(args) >= 2:
            robot = args[1]
        try:
            return original_teleop_loop(*args, **kwargs)
        finally:
            if robot is not None:
                _capture_follower_pose_if_requested(robot)

    teleoperate_module.teleop_loop = patched_teleop_loop


_patch_teleop_loop_pose_capture()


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
    teleoperate_module.main()
