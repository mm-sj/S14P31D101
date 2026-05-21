#!/usr/bin/env python3

from __future__ import annotations

import os
import time
from contextlib import nullcontext
from collections import deque
from numbers import Number

import torch

from gripper_safety import apply_gripper_safety_patch
from lerobot.datasets.lerobot_dataset import LeRobotDataset
from lerobot.robots.so_follower.so_follower import SOFollower
from lerobot.scripts import lerobot_record


def _env_flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "n", "off", ""}


def apply_calibration_auto_accept_patch() -> None:
    """Auto-accept calibration mismatch prompt for headless launch.

    LeRobot's SOFollower.calibrate() calls input() when cal file exists
    but motor EEPROM mismatches it. server.py spawns this script as a
    subprocess without a TTY, so input() blocks forever. This patch
    short-circuits the prompt: cal file exists → write it to motor EEPROM
    and return. Equivalent to the user pressing ENTER on the prompt.

    cal 파일이 아예 없는 경우는 원본 동작(새 calibration 측정) 그대로
    유지하므로, 단독 CLI 에서 직접 새 cal 측정하는 경로엔 영향 없음.

    Controlled by SO101_AUTO_ACCEPT_CAL (default: true).
    """
    if not _env_flag("SO101_AUTO_ACCEPT_CAL", True):
        return

    original_calibrate = SOFollower.calibrate

    def patched_calibrate(self):
        if self.calibration:
            print(
                f"[auto-accept-cal] Skipping mismatch prompt for id={self.id}, "
                "writing calibration file to motors",
                flush=True,
            )
            self.bus.write_calibration(self.calibration)
            return
        return original_calibrate(self)

    SOFollower.calibrate = patched_calibrate


def apply_keep_torque_on_disconnect_patch() -> None:
    """Prevent torque from being disabled when the robot disconnects.

    By default, LeRobot's SOFollower.disconnect() calls
    bus.disconnect(disable_torque=True), which causes the arm to drop
    suddenly.  This patch overrides the config so that torque remains
    enabled on disconnect, keeping the arm safely in place.

    Controlled by SO101_KEEP_TORQUE_ON_DISCONNECT (default: true).
    """
    if not _env_flag("SO101_KEEP_TORQUE_ON_DISCONNECT", True):
        return

    original_connect = SOFollower.connect

    def patched_connect(self, calibrate: bool = True):
        # Set BEFORE connect so it's effective even if connect() crashes
        self.config.disable_torque_on_disconnect = False
        original_connect(self, calibrate=calibrate)

    SOFollower.connect = patched_connect


def apply_goal_sync_on_enable_torque_patch() -> None:
    """Sync Goal_Position = Present_Position before enabling torque.

    When torque is re-enabled (e.g. after configure()), the motor snaps to
    its last Goal_Position which may differ from the current position,
    causing the arm to jerk violently ("벌떡").  This patch reads the
    current position and writes it as Goal before enabling torque.
    """
    from lerobot.motors.feetech import FeetechMotorsBus

    original_enable = FeetechMotorsBus.enable_torque

    def patched_enable_torque(self, motors=None, num_retry=0):
        try:
            motor_list = self._get_motors_list(motors)
            present = self.sync_read("Present_Position", motor_list, normalize=False)
            self.sync_write("Goal_Position", present, normalize=False)
        except Exception:
            pass  # best effort
        return original_enable(self, motors, num_retry=num_retry)

    FeetechMotorsBus.enable_torque = patched_enable_torque


def apply_act_queue_fastpath_patch() -> None:
    """Skip image preprocessing while ACT still has queued actions.

    LeRobot's generic predict_action path prepares camera observations before
    calling policy.select_action(). ACT only needs a new observation when its
    action queue is empty, so the default path wastes a full 3-camera image
    preprocessing pass for the other n_action_steps - 1 control ticks.
    """

    if not _env_flag("LEROBOT_ACT_QUEUE_FASTPATH", True):
        return

    original_predict_action = lerobot_record.predict_action

    def patched_predict_action(
        observation,
        policy,
        device,
        preprocessor,
        postprocessor,
        use_amp,
        task=None,
        robot_type=None,
    ):
        start_t = time.perf_counter()
        config = getattr(policy, "config", None)
        action_queue = getattr(policy, "_action_queue", None)
        temporal_ensemble_coeff = getattr(config, "temporal_ensemble_coeff", None)
        is_act_queue_policy = (
            getattr(config, "type", None) == "act"
            and action_queue is not None
            and getattr(config, "n_action_steps", 1) > 1
        )
        if is_act_queue_policy and len(action_queue) > 0 and temporal_ensemble_coeff is None:
            with (
                torch.inference_mode(),
                torch.autocast(device_type=device.type) if device.type == "cuda" and use_amp else nullcontext(),
            ):
                action = policy.select_action({})
                action = postprocessor(action)
            _timing_log("predict_action.queue", start_t)
            return action

        result = original_predict_action(
            observation=observation,
            policy=policy,
            device=device,
            preprocessor=preprocessor,
            postprocessor=postprocessor,
            use_amp=use_amp,
            task=task,
            robot_type=robot_type,
        )
        _timing_log("predict_action.full", start_t)
        return result

    lerobot_record.predict_action = patched_predict_action


_TIMING_COUNTERS: dict[str, int] = {}
_ACTION_LOG_COUNTER = 0
_ACTION_HISTORY: deque[dict[str, dict[str, float]]] = deque(maxlen=90)
_MOTOR_ORDER = (
    "shoulder_pan",
    "shoulder_lift",
    "elbow_flex",
    "wrist_flex",
    "wrist_roll",
    "gripper",
)
_MOTOR_SHORT = {
    "shoulder_pan": "sp",
    "shoulder_lift": "sl",
    "elbow_flex": "ef",
    "wrist_flex": "wf",
    "wrist_roll": "wr",
    "gripper": "gr",
}


def _timing_enabled() -> bool:
    return _env_flag("LEROBOT_RECORD_TIMING", False)


def _timing_log(name: str, start_t: float) -> None:
    if not _timing_enabled():
        return
    dt_ms = (time.perf_counter() - start_t) * 1000
    every = int(os.environ.get("LEROBOT_RECORD_TIMING_EVERY", "10"))
    threshold_ms = float(os.environ.get("LEROBOT_RECORD_TIMING_THRESHOLD_MS", "20"))
    count = _TIMING_COUNTERS.get(name, 0) + 1
    _TIMING_COUNTERS[name] = count
    if count == 1 or count % every == 0 or dt_ms >= threshold_ms:
        print(f"[timing] {name}: {dt_ms:.1f}ms", flush=True)


def apply_record_timing_patch() -> None:
    if not _timing_enabled() and not _env_flag("LEROBOT_ACTION_LOG", False):
        return

    original_get_observation = SOFollower.get_observation
    original_send_action = SOFollower.send_action
    original_add_frame = LeRobotDataset.add_frame

    def timed_get_observation(self):
        start_t = time.perf_counter()
        result = original_get_observation(self)
        _timing_log("robot.get_observation", start_t)
        return result

    def timed_send_action(self, action):
        start_t = time.perf_counter()
        present_pos = _present_positions_for_action(self, action)
        motor_status = _motor_status_for_action_log(self)
        result = original_send_action(self, action)
        _action_log(action, present_pos, result, motor_status)
        _timing_log("robot.send_action", start_t)
        return result

    def timed_add_frame(self, frame):
        start_t = time.perf_counter()
        result = original_add_frame(self, frame)
        _timing_log("dataset.add_frame", start_t)
        return result

    SOFollower.get_observation = timed_get_observation
    SOFollower.send_action = timed_send_action
    LeRobotDataset.add_frame = timed_add_frame


def _flatten_numbers(value) -> list[float]:
    if isinstance(value, torch.Tensor):
        return value.detach().float().cpu().reshape(-1).tolist()
    if isinstance(value, Number):
        return [float(value)]
    if isinstance(value, dict):
        out: list[float] = []
        for item in value.values():
            out.extend(_flatten_numbers(item))
        return out
    if isinstance(value, (list, tuple)):
        out: list[float] = []
        for item in value:
            out.extend(_flatten_numbers(item))
        return out
    return []


def _scalar_float(value) -> float | None:
    if isinstance(value, torch.Tensor):
        flat = value.detach().float().cpu().reshape(-1)
        if flat.numel() != 1:
            return None
        return float(flat.item())
    if isinstance(value, Number):
        return float(value)
    return None


def _action_items(action) -> list[tuple[str, float]]:
    if isinstance(action, dict):
        items = []
        for key, value in action.items():
            scalar = _scalar_float(value)
            if scalar is not None:
                items.append((str(key), scalar))
        return items
    return [(f"action[{idx}]", value) for idx, value in enumerate(_flatten_numbers(action))]


def _present_positions_for_action(robot, action) -> dict[str, float]:
    if not _env_flag("LEROBOT_ACTION_LOG", False):
        return {}
    if not isinstance(action, dict):
        return {}
    try:
        wanted = {key.removesuffix(".pos") for key in action if str(key).endswith(".pos")}
        present = robot.bus.sync_read("Present_Position")
        return {
            f"{motor}.pos": float(value)
            for motor, value in present.items()
            if motor in wanted
        }
    except Exception as exc:
        print(f"[action][warn] failed to read present position for diff: {type(exc).__name__}: {exc}", flush=True)
        return {}


def _motor_status_for_action_log(robot) -> dict[str, dict[str, float | str]]:
    if not _env_flag("LEROBOT_ACTION_LOG", False):
        return {}
    try:
        motors = [motor for motor in _MOTOR_ORDER if motor in robot.bus.motors]
        loads = robot.bus.sync_read("Present_Load", motors, normalize=False, num_retry=1)
        temps = robot.bus.sync_read("Present_Temperature", motors, normalize=False, num_retry=1)
    except Exception as exc:
        print(f"[motor][warn] failed to read load/temp: {type(exc).__name__}: {exc}", flush=True)
        return {}

    status: dict[str, dict[str, float | str]] = {}
    for motor in motors:
        raw_load = int(loads[motor])
        direction = "-" if raw_load < 0 else "+"
        status[motor] = {
            "load_pct": abs(raw_load) / 10.0,
            "load_dir": direction,
            "temperature_c": float(temps[motor]),
        }
    return status


def _fmt_list(values: list[float], limit: int = 12) -> str:
    shown = ", ".join(f"{v:.2f}" for v in values[:limit])
    if len(values) > limit:
        shown += ", ..."
    return f"[{shown}]"


def _fmt_raw_motor_status(motor_status: dict[str, dict[str, float | str]]) -> tuple[str, str]:
    load_parts = []
    temp_parts = []
    for motor in _MOTOR_ORDER:
        status = motor_status.get(motor)
        if not status:
            continue
        load_parts.append(f"{motor}={status['load_pct']:.1f}%{status['load_dir']}")
        temp_parts.append(f"{motor}={status['temperature_c']:.0f}C")
    return ",".join(load_parts), ",".join(temp_parts)


def _max_motor_load_temp(motor_status: dict[str, dict[str, float | str]]) -> tuple[float | None, float | None]:
    if not motor_status:
        return None, None
    load_max = max(float(status["load_pct"]) for status in motor_status.values())
    temp_max = max(float(status["temperature_c"]) for status in motor_status.values())
    return load_max, temp_max


def _update_action_history(
    target_by_motor: dict[str, float],
    present_by_motor: dict[str, float],
    sent_by_motor: dict[str, float],
    delta_by_motor: dict[str, float],
) -> None:
    global _ACTION_HISTORY
    window = int(os.environ.get("LEROBOT_ACTION_LOG_SPAN_WINDOW", "90"))
    if window > 0 and _ACTION_HISTORY.maxlen != window:
        entries = list(_ACTION_HISTORY)[-window:]
        _ACTION_HISTORY = deque(entries, maxlen=window)
    _ACTION_HISTORY.append(
        {
            "target": dict(target_by_motor),
            "present": dict(present_by_motor),
            "sent": dict(sent_by_motor),
            "delta": dict(delta_by_motor),
        }
    )


def _span_for(name: str) -> dict[str, float]:
    spans: dict[str, float] = {}
    if not _ACTION_HISTORY:
        return spans
    for motor in _MOTOR_ORDER:
        values = [entry[name][motor] for entry in _ACTION_HISTORY if motor in entry[name]]
        if values:
            spans[motor] = max(values) - min(values)
    return spans


def _max_abs_span(name: str) -> float:
    spans = _span_for(name)
    return max((abs(value) for value in spans.values()), default=0.0)


def _append_raw_action_log(
    step: int,
    values: list[float],
    present_values: list[float],
    deltas: list[float],
    sent_values: list[float],
    clamp_delta: list[float],
    motor_status: dict[str, dict[str, float | str]],
) -> None:
    raw_path = os.environ.get("LEROBOT_ACTION_RAW_LOG_FILE", "").strip()
    if not raw_path:
        return

    loads, temps = _fmt_raw_motor_status(motor_status)
    line = (
        f"step={step} "
        f"target={_fmt_list(values, limit=999)} "
        f"present={_fmt_list(present_values, limit=999)} "
        f"delta={_fmt_list(deltas, limit=999)} "
        f"sent={_fmt_list(sent_values, limit=999)} "
        f"clamp={_fmt_list(clamp_delta, limit=999)} "
        f"load={loads} "
        f"temp={temps}\n"
    )
    try:
        with open(raw_path, "a", encoding="utf-8") as file:
            file.write(line)
    except Exception as exc:
        print(f"[action][warn] failed to write raw action log: {type(exc).__name__}: {exc}", flush=True)


def _print_snapshot(
    step: int,
    target_by_motor: dict[str, float],
    present_by_motor: dict[str, float],
    sent_by_motor: dict[str, float],
    delta_by_motor: dict[str, float],
    clamp_by_motor: dict[str, float],
    motor_status: dict[str, dict[str, float | str]],
) -> None:
    print(f"[snap @ s={step}]", flush=True)
    print("       target  present     sent    delta   clamp", flush=True)
    for motor in _MOTOR_ORDER:
        name = _MOTOR_SHORT.get(motor, motor)
        target = target_by_motor.get(motor)
        present = present_by_motor.get(motor)
        sent = sent_by_motor.get(motor)
        delta = delta_by_motor.get(motor)
        clamp = clamp_by_motor.get(motor)
        target_text = f"{target:+.2f}" if target is not None else "--"
        present_text = f"{present:+.2f}" if present is not None else "--"
        sent_text = f"{sent:+.2f}" if sent is not None else "--"
        delta_text = f"{delta:+.2f}" if delta is not None else "--"
        clamp_text = f"{clamp:+.2f}" if clamp is not None else "--"
        print(
            f"  {name:>2} {target_text:>7} {present_text:>8} {sent_text:>8} {delta_text:>8} {clamp_text:>7}",
            flush=True,
        )

    target_span = _span_for("target")
    present_span = _span_for("present")
    sent_span = _span_for("sent")
    print(f"[span last {len(_ACTION_HISTORY)}]", flush=True)
    print("       target  present     sent", flush=True)
    for motor in _MOTOR_ORDER:
        name = _MOTOR_SHORT.get(motor, motor)
        target = target_span.get(motor)
        present = present_span.get(motor)
        sent = sent_span.get(motor)
        target_text = f"{target:.2f}" if target is not None else "--"
        present_text = f"{present:.2f}" if present is not None else "--"
        sent_text = f"{sent:.2f}" if sent is not None else "--"
        print(f"  {name:>2} {target_text:>7} {present_text:>8} {sent_text:>8}", flush=True)


def _action_log(
    action,
    present_pos: dict[str, float] | None = None,
    sent_action=None,
    motor_status: dict[str, dict[str, float | str]] | None = None,
) -> None:
    if not _env_flag("LEROBOT_ACTION_LOG", False):
        return

    global _ACTION_LOG_COUNTER
    _ACTION_LOG_COUNTER += 1
    values = _flatten_numbers(action)
    if not values:
        print(f"[action] step={_ACTION_LOG_COUNTER} type={type(action).__name__} values=(unprintable)", flush=True)
        return

    present_pos = present_pos or {}
    action_items = _action_items(action)
    present_values: list[float] = []
    deltas: list[float] = []
    target_by_motor: dict[str, float] = {}
    present_by_motor: dict[str, float] = {}
    delta_by_motor: dict[str, float] = {}
    if present_pos and action_items:
        for key, target in action_items:
            if key.endswith(".pos"):
                target_by_motor[key.removesuffix(".pos")] = target
            present = present_pos.get(key)
            if present is None:
                continue
            present_values.append(present)
            delta = target - present
            deltas.append(delta)
            if key.endswith(".pos"):
                motor = key.removesuffix(".pos")
                present_by_motor[motor] = present
                delta_by_motor[motor] = delta
    max_abs_delta = max((abs(value) for value in deltas), default=0.0)

    sent_values: list[float] = []
    clamp_delta: list[float] = []
    sent_by_motor: dict[str, float] = {}
    clamp_by_motor: dict[str, float] = {}
    if sent_action is not None:
        sent_values = _flatten_numbers(sent_action)
        if sent_values:
            if len(sent_values) == len(values):
                clamp_delta = [sent - target for sent, target in zip(sent_values, values)]
                sent_items = _action_items(sent_action)
                if len(sent_items) == len(action_items):
                    for (key, _target), (_sent_key, _sent), clamp in zip(action_items, sent_items, clamp_delta):
                        if key.endswith(".pos"):
                            motor = key.removesuffix(".pos")
                            sent_by_motor[motor] = _sent
                            clamp_by_motor[motor] = clamp
    max_abs_clamp = max((abs(value) for value in clamp_delta), default=0.0)

    _update_action_history(target_by_motor, present_by_motor, sent_by_motor, delta_by_motor)

    motor_status = motor_status or {}
    _append_raw_action_log(
        _ACTION_LOG_COUNTER,
        values,
        present_values,
        deltas,
        sent_values,
        clamp_delta,
        motor_status,
    )

    every = int(os.environ.get("LEROBOT_ACTION_LOG_EVERY", "10"))
    snapshot_every = int(os.environ.get("LEROBOT_ACTION_LOG_SNAPSHOT_EVERY", "30"))
    should_heartbeat = _ACTION_LOG_COUNTER == 1 or (every > 0 and _ACTION_LOG_COUNTER % every == 0)
    should_snapshot = snapshot_every > 0 and (
        _ACTION_LOG_COUNTER == 1 or _ACTION_LOG_COUNTER % snapshot_every == 0
    )

    if should_heartbeat:
        parts = [
            "[rt]",
            f"s={_ACTION_LOG_COUNTER}",
            f"dmax={max_abs_delta:.2f}",
            f"clamp={max_abs_clamp:.2f}",
            f"tspan={_max_abs_span('target'):.2f}",
            f"sspan={_max_abs_span('present'):.2f}",
            f"sent_span={_max_abs_span('sent'):.2f}",
        ]
        print(" ".join(parts), flush=True)

    if should_snapshot:
        _print_snapshot(
            _ACTION_LOG_COUNTER,
            target_by_motor,
            present_by_motor,
            sent_by_motor,
            delta_by_motor,
            clamp_by_motor,
            motor_status,
        )

    # ---------------------------------------------------------
    # Auto-stop (Early Stopping) Heuristic
    # 최소 3초(90프레임) 진행 후, 최근 윈도우(기본 30프레임=1초) 내 움직임이 1.5도 미만이면 조기 종료
    # ---------------------------------------------------------
    # NOTE: 같은 함수에서 위쪽에 os.environ 호출이 있어, 여기서 `import os` 하면
    # Python 이 os 를 local 로 분류 → 위쪽 호출이 UnboundLocalError. module 상위 import 사용.
    auto_stop_enabled = os.environ.get("LEROBOT_AUTO_STOP_ENABLE", "false").strip().lower() == "true"
    auto_stop_min_steps = int(os.environ.get("LEROBOT_AUTO_STOP_MIN_STEPS", "90"))
    auto_stop_threshold = float(os.environ.get("LEROBOT_AUTO_STOP_THRESHOLD", "1.5"))

    if auto_stop_enabled and _ACTION_LOG_COUNTER > auto_stop_min_steps:
        tspan = _max_abs_span('target')
        sspan = _max_abs_span('present')
        # target(목표 궤적)과 present(실제 로봇 팔) 둘 다 거의 멈췄을 때만 종료
        if tspan < auto_stop_threshold and sspan < auto_stop_threshold:
            print(f"\\n🚨 [auto_stop] 작업 완료 감지! (최근 움직임 없음: target_span={tspan:.2f}, present_span={sspan:.2f})")
            print("🚨 [auto_stop] 조기 종료(Early Stopping)를 실행합니다.\\n", flush=True)
            raise RuntimeError("AutoStopEarly")


# LeRobot camera key (config name) → BE camera_id 매핑
# ACT 가 카메라 점유한 동안 lerobot 이 읽은 frame 을 BE 로 미러 → FE 영상 끊김 방지.
# front (D456) 는 commit 00c49f5 에서 1호기→2호기 이전 후 추가됨.
LEROBOT_TO_BE_CAMERA_ID = {
    "front": "top",
    "wrist_left": "arm-left",
    "wrist_right": "arm-right",
}


def apply_frame_upload_patch() -> None:
    """LeRobot ACT policy 실행 중에도 wrist 카메라 frame 을 BE 로 업로드.

    SOFollower.get_observation() 반환 dict 에 들어있는 wrist_left / wrist_right
    frame 을 vision/be_uploader 의 drop-latest 큐로 enqueue. lerobot 내부 로직
    무영향, BE 다운/지연 시에도 capture/추론 무영향.

    Controlled by LEROBOT_FRAME_UPLOAD (default: true).
    BE_URL 또는 BACKEND_HOST 필요 (없으면 patch 스킵).
    """
    if not _env_flag("LEROBOT_FRAME_UPLOAD", True):
        return

    be_url = os.environ.get("BE_URL", "").strip().rstrip("/")
    if not be_url:
        host = os.environ.get("BACKEND_HOST", "").strip()
        if host:
            be_url = f"http://{host}:8000"
    if not be_url:
        print("[frame_upload] BE_URL/BACKEND_HOST 미설정 — frame upload patch 스킵", flush=True)
        return

    # vision/be_uploader 가 embedded/ 트리에 있으므로 sys.path 보강
    import sys
    from pathlib import Path
    embedded_root = Path(__file__).resolve().parents[3]  # runtime → lerobot → scripts → embedded
    if str(embedded_root) not in sys.path:
        sys.path.insert(0, str(embedded_root))

    try:
        from vision.be_uploader import enqueue_frame, start_upload_worker
    except Exception as exc:  # noqa: BLE001
        print(f"[frame_upload] vision.be_uploader import 실패: {exc}", flush=True)
        return

    upload_q = start_upload_worker(be_url)
    if upload_q is None:
        return

    import time as _time

    original_get_observation = SOFollower.get_observation
    last_upload: dict[str, float] = {}
    upload_interval_s = 0.2  # 5fps — JPEG 인코딩이 매 obs(30Hz) 호출되면 CPU 낭비

    def patched_get_observation(self):
        obs = original_get_observation(self)
        if isinstance(obs, dict):
            now = _time.monotonic()
            for lerobot_key, be_key in LEROBOT_TO_BE_CAMERA_ID.items():
                frame = obs.get(lerobot_key)
                if frame is None:
                    continue
                if now - last_upload.get(be_key, 0.0) < upload_interval_s:
                    continue
                enqueue_frame(upload_q, be_key, frame)
                last_upload[be_key] = now
        return obs

    SOFollower.get_observation = patched_get_observation
    print(f"[frame_upload] SOFollower.get_observation patched (be_url={be_url})", flush=True)


def apply_camera_daemon_patch() -> None:
    """LeRobot 의 `make_cameras_from_configs` 를 가로채 ShmCameraAdapter 반환.

    LeRobot 은 D456/wrist 하드웨어를 직접 열지 않고 camera_daemon SHM 에서
    프레임을 받는다. 다른 프로세스(top_yolo_runner, wrist_to_server)도 같은 SHM
    을 동시에 소비 가능 — baton-pass 불필요.

    camera_daemon 항상 가동이 시스템 표준 (j1.sh / j2.sh 가 자동 기동).
    """
    # vision/ 가 embedded/ 트리 루트에 있으므로 sys.path 보강
    import sys
    from pathlib import Path
    embedded_root = Path(__file__).resolve().parents[3]
    if str(embedded_root) not in sys.path:
        sys.path.insert(0, str(embedded_root))

    try:
        from lerobot.cameras import utils as lr_cam_utils
        from vision.lerobot_camera_adapter import ShmCameraAdapter
    except Exception as exc:  # noqa: BLE001
        print(f"[camera_daemon_patch] import 실패: {exc}", flush=True)
        return

    def patched_make(camera_configs):
        adapters = {}
        for key, cfg in camera_configs.items():
            adapters[key] = ShmCameraAdapter(lerobot_key=key, config=cfg)
        print(
            f"[camera_daemon_patch] make_cameras_from_configs patched — "
            f"{len(adapters)} 카메라가 SHM 어댑터로 전환됨: {list(adapters.keys())}",
            flush=True,
        )
        return adapters

    lr_cam_utils.make_cameras_from_configs = patched_make

    # `from lerobot.cameras.utils import make_cameras_from_configs` 로 이미 로컬에 캡처한
    # 모듈들을 같이 rebind — 안 그러면 lr_cam_utils attr 만 바꿔봐야 무력화됨.
    # record_with_safety 의 top-level import 가 so_follower 등을 먼저 끌어와서 발생.
    rebound = []
    for mod_name, mod in list(sys.modules.items()):
        if not mod_name.startswith("lerobot."):
            continue
        fn = getattr(mod, "make_cameras_from_configs", None)
        if fn is None or fn is patched_make:
            continue
        mod.make_cameras_from_configs = patched_make
        rebound.append(mod_name)
    if rebound:
        print(f"[camera_daemon_patch] local rebind: {rebound}", flush=True)


def apply_rerecord_video_png_cleanup_patch() -> None:
    """rerecord(←) 시 video dtype 카메라의 PNG 디렉토리가 안 지워지는 버그 회피.

    LeRobot 0.4.4 / codebase v3.0 의 LeRobotDataset.clear_episode_buffer
    (lerobot_dataset.py:1598) 가 self.meta.image_keys 만 순회한다.
    image_keys 는 dtype=='image' 인 카메라만 포함하고, 우리 record 흐름은
    dtype=='video' 이므로 ← 누른 시점의 잔재 PNG 가 그대로 남는다. 다음 →
    저장 시 encode_video_frames 가 디렉토리를 glob 하여 모두 인코딩하므로
    mp4 에 잉여 프레임이 박히고 to_timestamp 도 그만큼 길어진다.

    bug 015 관련: 이 patch 는 ← 키 폐기 경로만 보호. power-off / SIGKILL 같이
    clear_episode_buffer 자체가 안 불리는 경로는 apply_startup_stale_png_cleanup_patch
    가 record 시작 시점에 별도로 정리.
    """
    import shutil
    import inspect
    import numpy as np

    original_clear = LeRobotDataset.clear_episode_buffer

    def _ep_idx_scalar(value):
        if value is None:
            return None
        if isinstance(value, np.ndarray):
            return int(value.item() if value.size == 1 else value.reshape(-1)[0])
        if isinstance(value, (list, tuple)):
            return int(value[0]) if value else None
        return int(value)

    def patched_clear(self, delete_images: bool = True) -> None:
        if delete_images and self.episode_buffer is not None:
            if self.image_writer is not None:
                self._wait_image_writer()
            ep_idx = _ep_idx_scalar(self.episode_buffer.get("episode_index"))
            if ep_idx is not None:
                removed_dirs = 0
                total_bytes = 0
                cam_keys = list(set(getattr(self.meta, "camera_keys", [])))
                for cam_key in cam_keys:
                    d = self._get_image_file_dir(ep_idx, cam_key)
                    if d.is_dir():
                        # size 계산 (logging 용)
                        try:
                            total_bytes += sum(p.stat().st_size for p in d.rglob("*") if p.is_file())
                        except OSError:
                            pass
                        shutil.rmtree(d)
                        removed_dirs += 1
                        print(f"[rerecord_cleanup] removed stale PNG dir: {d}", flush=True)
                print(
                    f"[rerecord_cleanup] clear ep={ep_idx} root={self.root} "
                    f"camera_keys={cam_keys} removed={removed_dirs} "
                    f"bytes={total_bytes // (1024*1024)}MB",
                    flush=True,
                )
        # 원본은 streaming_encoder cancel + episode_buffer reset 만 위임.
        # _wait_image_writer 는 위에서 이미 호출했으므로 중복 방지를 위해 delete_images=False.
        return original_clear(self, delete_images=False)

    # idempotency: 이미 patch 적용된 함수면 다시 wrap 하지 않음 (모듈 cache 충돌 방지).
    if getattr(LeRobotDataset.clear_episode_buffer, "_em_rerecord_cleanup_patched", False):
        print("[rerecord_cleanup] patch already applied, skip", flush=True)
        return
    patched_clear._em_rerecord_cleanup_patched = True  # noqa: SLF001
    LeRobotDataset.clear_episode_buffer = patched_clear

    # 검증 로그: 어느 모듈의 LeRobotDataset 를 패치했는지 print (import 경로 drift 진단용).
    cls_module = getattr(LeRobotDataset, "__module__", "?")
    cls_file = inspect.getsourcefile(LeRobotDataset) or "?"
    print(
        f"[rerecord_cleanup] patch applied class={cls_module}.LeRobotDataset "
        f"file={cls_file}",
        flush=True,
    )


# bug 015 — record 시작 시 stale images/<cam>/episode-{>= total_episodes}/ 자동 정리
# + 동시 record 충돌 방지용 dataset lock.
_EM_RECORD_LOCK_FILE_HANDLES: list = []  # gc 방지 (lock 유지 동안 fd 살아있어야 함)


def apply_startup_stale_png_cleanup_patch() -> None:
    """power-off / SIGKILL 잔재 cleanup + record dataset lock.

    bug 015 케이스 B 대응. power-off 로 save_episode() 호출 전에 종료되면
    images/<cam>/episode-N/ 에 PNG 만 남고 mp4/parquet 은 commit 안 됨.
    재시작 record 시 LeRobotDataset 가 같은 dataset 을 resume 하면 이 stale
    PNG 들이 다음 → 저장 시 encode_video_frames 의 glob 에 잡혀 잉여 프레임으로
    박힐 위험. record 시작 시점에 total_episodes 보다 큰 인덱스 디렉토리 자동 정리.

    동시에 같은 dataset root 에 두 record 가 동시 진입하면 cleanup ↔ encode 가
    경합할 수 있으므로 non-blocking fcntl.flock 으로 lock 획득 못 하면 raise.

    환경 변수:
      LEROBOT_STALE_PNG_CLEANUP=auto (기본) — 자동 삭제. =dry-run 이면 경고만.
    """
    import fcntl
    import functools
    import os
    import shutil

    original_init = LeRobotDataset.__init__
    # LeRobotDataset.create() 는 classmethod — non-resume 경로에서 __init__ 우회.
    # 둘 다 wrap 해야 record 모든 진입점 보호 (Codex review task-mp4s8dbi-ixrf8t).
    original_create = LeRobotDataset.create

    def _parse_episode_index(name: str):
        # "episode-000098" -> 98
        if not name.startswith("episode-"):
            return None
        try:
            return int(name.split("-", 1)[1])
        except (ValueError, IndexError):
            return None

    def _acquire_record_lock(root) -> None:
        lock_path = root / ".em_record.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        # "a+" 로 열어서 lock 획득 전 truncate 안 되게. 락 성공 후에야 비우고 pid write.
        # 다른 record 가 이미 점유 중이면 LOCK_NB 실패 시 기존 pid 파일 내용 보존.
        fh = open(lock_path, "a+")
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            fh.close()
            raise RuntimeError(
                f"[record_lock] dataset {root} 에 다른 record 가 이미 작업 중입니다. "
                f"lock 파일: {lock_path}"
            )
        # 락 획득 성공 시점에 truncate + 새 pid write.
        fh.seek(0)
        fh.truncate()
        fh.write(f"pid={os.getpid()}\n")
        fh.flush()
        _EM_RECORD_LOCK_FILE_HANDLES.append(fh)

    def _cleanup_stale_png_dirs(root, total_episodes: int) -> None:
        images_root = root / "images"
        if not images_root.is_dir():
            return
        mode = os.getenv("LEROBOT_STALE_PNG_CLEANUP", "auto").strip().lower()
        removed = 0
        kept_legacy = 0
        skipped = 0
        total_bytes = 0
        for cam_dir in sorted(images_root.iterdir()):
            if not cam_dir.is_dir():
                continue
            for ep_dir in sorted(cam_dir.iterdir()):
                if not ep_dir.is_dir():
                    continue
                ep_idx = _parse_episode_index(ep_dir.name)
                if ep_idx is None:
                    print(f"[stale_png_cleanup] skip (unparseable): {ep_dir}", flush=True)
                    skipped += 1
                    continue
                if ep_idx < total_episodes:
                    # legacy / batched 흐름의 정상 폴더일 수 있음. 자동 삭제 안 함.
                    print(f"[stale_png_cleanup] keep (committed ep): {ep_dir}", flush=True)
                    kept_legacy += 1
                    continue
                # ep_idx >= total_episodes — orphan 후보
                try:
                    size = sum(p.stat().st_size for p in ep_dir.rglob("*") if p.is_file())
                except OSError:
                    size = 0
                total_bytes += size
                if mode == "dry-run":
                    print(
                        f"[stale_png_cleanup] would remove (dry-run): {ep_dir} "
                        f"({size // (1024*1024)}MB)",
                        flush=True,
                    )
                else:
                    shutil.rmtree(ep_dir)
                    print(
                        f"[stale_png_cleanup] removed orphan: {ep_dir} "
                        f"({size // (1024*1024)}MB)",
                        flush=True,
                    )
                    removed += 1
        print(
            f"[stale_png_cleanup] root={root} total_episodes={total_episodes} "
            f"mode={mode} removed={removed} kept={kept_legacy} skipped={skipped} "
            f"bytes={total_bytes // (1024*1024)}MB",
            flush=True,
        )

    def _post_init_lock_and_cleanup(dataset_instance) -> None:
        """LeRobotDataset 객체 한 개에 대해 lock 획득 + stale cleanup 실행.

        __init__ wrap (resume 경로) 과 create() wrap (신규 dataset 경로) 둘 다
        호출. 신규 dataset 은 total_episodes=0 이라 cleanup 은 no-op 이지만 lock 은 획득.
        """
        try:
            total_episodes = int(dataset_instance.meta.total_episodes)
        except (AttributeError, TypeError, ValueError):
            print(
                f"[stale_png_cleanup] skip — total_episodes 못 읽음: "
                f"{getattr(dataset_instance, 'root', '?')}",
                flush=True,
            )
            return
        root = dataset_instance.root
        _acquire_record_lock(root)
        _cleanup_stale_png_dirs(root, total_episodes)

    @functools.wraps(original_init)
    def patched_init(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        _post_init_lock_and_cleanup(self)

    # original_create 는 classmethod — __func__ 로 underlying function 접근.
    original_create_func = original_create.__func__ if hasattr(original_create, "__func__") else original_create

    @functools.wraps(original_create_func)
    def patched_create_func(cls, *args, **kwargs):
        obj = original_create_func(cls, *args, **kwargs)
        _post_init_lock_and_cleanup(obj)
        return obj

    if getattr(LeRobotDataset.__init__, "_em_stale_png_cleanup_patched", False):
        print("[stale_png_cleanup] patch already applied, skip", flush=True)
        return
    patched_init._em_stale_png_cleanup_patched = True  # noqa: SLF001
    patched_create_func._em_stale_png_cleanup_patched = True  # noqa: SLF001
    LeRobotDataset.__init__ = patched_init
    LeRobotDataset.create = classmethod(patched_create_func)

    import inspect
    cls_file = inspect.getsourcefile(LeRobotDataset) or "?"
    print(
        f"[stale_png_cleanup] patch applied class={LeRobotDataset.__module__}.LeRobotDataset "
        f"file={cls_file} — __init__ + create() 둘 다 wrap, "
        f"record 시작 시 images/<cam>/episode-{{>=total_episodes}}/ 자동 정리 + dataset lock 활성화",
        flush=True,
    )


def apply_pil_load_truncated_images_patch() -> None:
    """PIL 이 truncated PNG 에서도 raise 하지 않고 가능한 만큼 디코드하게 한다.

    bug 012 회피: encode_video_frames (video_utils.py:432, 467) 가
    PIL.Image.open 으로 PNG 를 차례로 읽어 PyAV 에 push 하는데,
    image_writer 는 atomic write 가 아니라 partial flush 시점에 truncated
    PNG 가 디스크에 남을 수 있다. LOAD_TRUNCATED_IMAGES=True 면 raise 대신
    가능한 만큼 디코드한다 — 끝부분 한두 프레임이 미세 손상돼도 인코딩이
    통과한다.
    """
    from PIL import ImageFile
    ImageFile.LOAD_TRUNCATED_IMAGES = True
    print("[pil_truncated] PIL.ImageFile.LOAD_TRUNCATED_IMAGES = True", flush=True)


def apply_realsense_max_age_patch() -> None:
    """RealSenseCamera.read_latest 의 stale-frame 임계를 늘려 timeout 회피.

    LeRobot 의 RealSenseCamera.read_latest(max_age_ms: int = 500) 는 latest
    frame 이 500ms 이상 묵으면 TimeoutError. bimanual (28_record_bimanual)
    처럼 BiSOFollower.get_observation 이 left/right 직렬 처리해 main loop
    step 시간이 길어지거나, CPU/USB 부하로 RealSense producer thread 의
    frame 갱신이 일시 stall 하면 이 임계를 빠듯하게 초과해 record 가 죽는다.

    LeRobot 호출자 (so_follower.get_observation 의 `cam.read_latest()`) 가
    인자를 명시 안 하므로 default 만 늘리면 충분. monkey-patch 로 default 만
    교체 — 저장되는 frame 자체는 동일, dataset 형식 무관, 학습/추론 호환성
    영향 없음.

    Controlled by REALSENSE_MAX_AGE_MS (default 2000). 0 또는 음수면 패치 안 함
    (원본 500ms 유지).
    """
    raw = os.environ.get("REALSENSE_MAX_AGE_MS", "2000").strip()
    try:
        max_age_ms = int(raw)
    except ValueError:
        print(
            f"[realsense_max_age][warn] 잘못된 REALSENSE_MAX_AGE_MS={raw!r}, 패치 안 함",
            flush=True,
        )
        return
    if max_age_ms <= 0:
        return

    try:
        from lerobot.cameras.realsense.camera_realsense import RealSenseCamera
    except Exception as exc:
        print(
            f"[realsense_max_age][warn] RealSenseCamera import 실패: {exc!r}",
            flush=True,
        )
        return

    original = RealSenseCamera.read_latest

    def patched_read_latest(self, max_age_ms=max_age_ms):
        return original(self, max_age_ms=max_age_ms)

    RealSenseCamera.read_latest = patched_read_latest
    print(
        f"[realsense_max_age] RealSenseCamera.read_latest default → {max_age_ms}ms",
        flush=True,
    )


if __name__ == "__main__":
    apply_calibration_auto_accept_patch()
    apply_keep_torque_on_disconnect_patch()
    apply_goal_sync_on_enable_torque_patch()
    apply_gripper_safety_patch()
    apply_act_queue_fastpath_patch()
    apply_record_timing_patch()
    apply_camera_daemon_patch()  # ← 카메라 하드웨어 직접 점유 → SHM 어댑터 전환
    apply_frame_upload_patch()
    apply_rerecord_video_png_cleanup_patch()
    apply_startup_stale_png_cleanup_patch()
    apply_pil_load_truncated_images_patch()
    # S14P31D101-368: ROI dataset 학습 모델 추론 시 카메라 frame 에 동일 처리 적용.
    # env LEROBOT_ROI_ENABLE 안 켜져 있으면 no-op. 33_run_policy_roi.sh 가 set.
    try:
        from apply_roi_patch import apply_roi_patch
        apply_roi_patch()
    except ImportError:
        pass
    apply_realsense_max_age_patch()
    lerobot_record.main()
