#!/usr/bin/env python3
"""Persistent LeRobot policy daemon for low-latency eval runs.

The daemon keeps the selected robot, cameras, and ACT policy warm, then accepts
one JSON request per Unix-socket connection:

    {"action": "run", "policy_name": "buds_left", "task_id": "..."}

If POLICY_DAEMON=off, this process exits with status 0 so launchers can start it
unconditionally while retaining an environment toggle.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path
from types import MethodType
from typing import Any

SOCKET_PATH = Path("/tmp/policy_daemon.sock")
ESTOP_FILE = Path("/tmp/.estop")
ROOT_DIR = Path(__file__).resolve().parents[3]  # embedded/
LEGACY_ESTOP_FILE = ROOT_DIR.parent / ".estop"
RUNTIME_DIR = Path(__file__).resolve().parent

# lerobot/utils/constants.py가 HF_LEROBOT_CALIBRATION을 import time에 읽고 frozen.
# _install_safety_patches() → record_with_safety → lerobot import 전에 설정 필수.
os.environ.setdefault("HF_LEROBOT_CALIBRATION", str(ROOT_DIR / "calibration" / "lerobot" / "shared"))

_CAM_ID_MAP: dict[str, str] = {
    "wrist_left":  "arm-left",
    "wrist_right": "arm-right",
    "front":       "top",
}

sys.path.insert(0, str(ROOT_DIR))
sys.path.insert(0, str(RUNTIME_DIR))

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("policy_daemon")


class EstopError(RuntimeError):
    """Raised when /tmp/.estop is observed during policy execution."""


def _env_flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "n", "off", ""}


def _estop_seen() -> bool:
    return ESTOP_FILE.exists() or LEGACY_ESTOP_FILE.exists()


def _resolve_profile(profile: str) -> Path:
    candidates = [
        Path(profile),
        ROOT_DIR / profile,
        ROOT_DIR / "config" / "lerobot" / f"eval_{profile}.env",
        ROOT_DIR / "config" / "lerobot" / f"eval{profile}.env",
    ]
    for path in candidates:
        if path.is_file():
            return path
    raise FileNotFoundError(f"eval profile not found: {profile}")


def _load_runtime_env(profile: str) -> dict[str, str]:
    eval_env = _resolve_profile(profile)
    robot_env = ROOT_DIR / "config" / "lerobot" / "robot.env"
    host_env = ROOT_DIR / "config" / "lerobot" / "host.local.env"
    common_env = ROOT_DIR / "scripts" / "lerobot" / "lib" / "common_env.sh"

    script = r"""
set -euo pipefail
cd "$ROOT_DIR"
export HF_LEROBOT_CALIBRATION="${HF_LEROBOT_CALIBRATION:-$ROOT_DIR/calibration/lerobot/shared}"
if [[ -f "$HOST_ENV" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "$HOST_ENV"
  set +a
fi
set -a
# shellcheck disable=SC1090
source "$ROBOT_ENV"
# shellcheck disable=SC1090
source "$EVAL_ENV"
set +a
# shellcheck disable=SC1090
source "$COMMON_ENV"
SELECTED_SIDE="$(resolve_selected_side "${ARM_SIDE:-}" || true)"
if [[ -n "${ARM_SIDES:-}" && -z "$SELECTED_SIDE" ]]; then
  echo "policy daemon requires one side: ARM_SIDE=left or right" >&2
  exit 2
fi
if [[ -n "$SELECTED_SIDE" ]]; then
  export_side_runtime_env "$SELECTED_SIDE"
fi
export EVAL_ENV SELECTED_SIDE
env -0
"""
    env = {
        **os.environ,
        "ROOT_DIR": str(ROOT_DIR),
        "HOST_ENV": str(host_env),
        "ROBOT_ENV": str(robot_env),
        "EVAL_ENV": str(eval_env),
        "COMMON_ENV": str(common_env),
    }
    proc = subprocess.run(
        ["bash", "-lc", script],
        cwd=str(ROOT_DIR),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    values: dict[str, str] = {}
    for item in proc.stdout.split(b"\0"):
        if not item or b"=" not in item:
            continue
        key, value = item.split(b"=", 1)
        values[key.decode()] = value.decode()
    return values


def _bool_text(value: str | None, default: bool = False) -> str:
    if value is None:
        return "true" if default else "false"
    return "true" if value.strip().lower() in {"1", "true", "yes", "y", "on"} else "false"


def _resolve_realsense_serial(serial: str) -> str:
    if not serial or serial == "auto":
        import pyrealsense2 as rs

        ctx = rs.context()
        serials = [dev.get_info(rs.camera_info.serial_number) for dev in ctx.devices]
        if len(serials) != 1:
            raise RuntimeError(f"EVAL_FRONT_SERIAL=auto requires exactly one RealSense, found {serials}")
        return serials[0]
    return serial


def _build_robot_cameras(env: dict[str, str]) -> str:
    front_serial = _resolve_realsense_serial(env.get("EVAL_FRONT_SERIAL", "auto"))
    wrist_left = env.get("EVAL_WRIST_LEFT_DEVICE", "")
    wrist_right = env.get("EVAL_WRIST_RIGHT_DEVICE", "")
    if not wrist_left:
        raise RuntimeError("EVAL_WRIST_LEFT_DEVICE is required for policy daemon")

    wrist_right_active = not (
        _bool_text(env.get("AUX_CAMERA_ARM_ENABLE"), True) == "false"
        and env.get("CAMERA_MODE", "") == "front_wrist_left"
    )
    if wrist_right_active and not wrist_right:
        raise RuntimeError("EVAL_WRIST_RIGHT_DEVICE is required for this policy")

    cameras = (
        "{ "
        f'front: {{type: intelrealsense, serial_number_or_name: "{front_serial}", '
        f'width: {env.get("EVAL_FRONT_WIDTH", "640")}, height: {env.get("EVAL_FRONT_HEIGHT", "480")}, '
        f'fps: {env.get("EVAL_FRONT_FPS", "15")}, warmup_s: {env.get("EVAL_FRONT_WARMUP_S", "1")}, '
        f'use_depth: {_bool_text(env.get("EVAL_FRONT_USE_DEPTH"), False)}}}, '
        f'wrist_left: {{type: opencv, index_or_path: "{wrist_left}", '
        f'width: {env.get("EVAL_WRIST_LEFT_WIDTH", "640")}, height: {env.get("EVAL_WRIST_LEFT_HEIGHT", "480")}, '
        f'fps: {env.get("EVAL_WRIST_LEFT_FPS", "30")}, warmup_s: {env.get("EVAL_WRIST_LEFT_WARMUP_S", "1")}, '
        f'fourcc: "{env.get("EVAL_WRIST_LEFT_FOURCC", "MJPG")}", backend: {env.get("EVAL_WRIST_LEFT_BACKEND", "200")}}}'
    )
    if wrist_right_active:
        cameras += (
            f', wrist_right: {{type: opencv, index_or_path: "{wrist_right}", '
            f'width: {env.get("EVAL_WRIST_RIGHT_WIDTH", "640")}, height: {env.get("EVAL_WRIST_RIGHT_HEIGHT", "480")}, '
            f'fps: {env.get("EVAL_WRIST_RIGHT_FPS", "30")}, warmup_s: {env.get("EVAL_WRIST_RIGHT_WARMUP_S", "1")}, '
            f'fourcc: "{env.get("EVAL_WRIST_RIGHT_FOURCC", "MJPG")}", backend: {env.get("EVAL_WRIST_RIGHT_BACKEND", "200")}}}'
        )
    cameras += " }"
    return cameras


def _make_dataset_repo_id(env: dict[str, str], task_id: str) -> str:
    if env.get("EVAL_DATASET_REPO_ID"):
        return env["EVAL_DATASET_REPO_ID"]
    prefix = env.get("EVAL_DATASET_PREFIX")
    if not prefix:
        raise RuntimeError("EVAL_DATASET_PREFIX is required when EVAL_DATASET_REPO_ID is empty")
    suffix = time.strftime("%Y%m%d_%H%M%S")
    clean_task = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in task_id)[:40] or "daemon"
    return f"{prefix.rstrip('_')}_{suffix}_{clean_task}"


def _parse_record_config(args: list[str]):
    """parser.wrap()을 사용해 RecordConfig 파싱.

    `from __future__ import annotations` 때문에 `parser.wrap()`이 raw annotation에서
    문자열 "RecordConfig"를 받아 `__get_path_fields__` 검사 등이 모두 실패한다
    (--policy.path 같은 path field 인자가 unrecognized로 떨어짐).
    `get_type_hints()`로 annotation을 실제 클래스로 resolve해서 `__annotations__`에
    덮어쓰면 lerobot 내부 path/plugin 처리가 정상 동작한다.
    """
    from lerobot.configs import parser
    from lerobot.scripts.lerobot_record import RecordConfig

    def _parse(cfg):
        return cfg

    _parse.__annotations__ = {"cfg": RecordConfig}

    old_argv = sys.argv
    try:
        sys.argv = ["policy_daemon", *args]
        return parser.wrap()(_parse)()
    finally:
        sys.argv = old_argv


def _config_args(env: dict[str, str], dataset_repo_id: str) -> list[str]:
    args = [
        f"--robot.type={env['ROBOT_TYPE']}",
        f"--robot.port={env['ROBOT_PORT']}",
        f"--robot.id={env['ROBOT_ID']}",
        f"--robot.cameras={env['ROBOT_CAMERAS']}",
        f"--policy.path={env['POLICY_REPO_ID']}",
        f"--dataset.repo_id={dataset_repo_id}",
        f"--dataset.single_task={env['SINGLE_TASK']}",
        f"--dataset.fps={env.get('FPS', '30')}",
        f"--dataset.episode_time_s={env.get('EPISODE_TIME_S', '300')}",
        f"--dataset.reset_time_s={env.get('RESET_TIME_S', '8')}",
        f"--dataset.push_to_hub={_bool_text(env.get('PUSH_EVAL_TO_HUB'), False)}",
        "--dataset.num_episodes=1",
        "--play_sounds=false",
    ]
    if env.get("MAX_RELATIVE_TARGET"):
        args.append(f"--robot.max_relative_target={env['MAX_RELATIVE_TARGET']}")
    if env.get("EVAL_DATASET_ROOT"):
        args.append(f"--dataset.root={env['EVAL_DATASET_ROOT']}")
    if env.get("DISPLAY_DATA"):
        args.append(f"--display_data={env['DISPLAY_DATA']}")
    return args


def _install_safety_patches() -> None:
    from record_with_safety import (
        apply_act_queue_fastpath_patch,
        apply_calibration_auto_accept_patch,
        apply_camera_daemon_patch,
        apply_frame_upload_patch,
        apply_goal_sync_on_enable_torque_patch,
        apply_keep_torque_on_disconnect_patch,
        apply_record_timing_patch,
    )
    from gripper_safety import apply_gripper_safety_patch

    apply_calibration_auto_accept_patch()
    apply_keep_torque_on_disconnect_patch()
    apply_goal_sync_on_enable_torque_patch()
    apply_gripper_safety_patch()
    apply_act_queue_fastpath_patch()
    apply_record_timing_patch()
    # camera_daemon SHM 어댑터로 카메라 클래스 swap — frame_upload 패치보다 먼저.
    apply_camera_daemon_patch()
    apply_frame_upload_patch()


class PolicyRuntime:
    def __init__(self, profile: str) -> None:
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        self.profile = profile
        self.env = _load_runtime_env(profile)
        self.env["ROBOT_CAMERAS"] = self.env.get("ROBOT_CAMERAS_DIRECT") or _build_robot_cameras(self.env)
        os.environ.update(self.env)

        from lerobot.datasets.lerobot_dataset import LeRobotDataset
        from lerobot.scripts import lerobot_record

        lerobot_record.register_third_party_plugins()
        warm_repo_id = _make_dataset_repo_id(self.env, "daemon_warm")
        self.cfg = _parse_record_config(_config_args(self.env, warm_repo_id))
        self.robot = lerobot_record.make_robot_from_config(self.cfg.robot)
        (
            self.teleop_action_processor,
            self.robot_action_processor,
            self.robot_observation_processor,
        ) = lerobot_record.make_default_processors()
        self.dataset_features = lerobot_record.combine_feature_dicts(
            lerobot_record.aggregate_pipeline_dataset_features(
                pipeline=self.teleop_action_processor,
                initial_features=lerobot_record.create_initial_features(action=self.robot.action_features),
                use_videos=self.cfg.dataset.video,
            ),
            lerobot_record.aggregate_pipeline_dataset_features(
                pipeline=self.robot_observation_processor,
                initial_features=lerobot_record.create_initial_features(observation=self.robot.observation_features),
                use_videos=self.cfg.dataset.video,
            ),
        )
        warm_dataset = LeRobotDataset.create(
            self.cfg.dataset.repo_id,
            self.cfg.dataset.fps,
            root=self.cfg.dataset.root,
            robot_type=self.robot.name,
            features=self.dataset_features,
            use_videos=self.cfg.dataset.video,
            image_writer_processes=self.cfg.dataset.num_image_writer_processes,
            image_writer_threads=self.cfg.dataset.num_image_writer_threads_per_camera * len(self.robot.cameras),
            batch_encoding_size=self.cfg.dataset.video_encoding_batch_size,
            vcodec=self.cfg.dataset.vcodec,
            streaming_encoding=self.cfg.dataset.streaming_encoding,
            encoder_queue_maxsize=self.cfg.dataset.encoder_queue_maxsize,
            encoder_threads=self.cfg.dataset.encoder_threads,
        )
        try:
            self.policy = lerobot_record.make_policy(self.cfg.policy, ds_meta=warm_dataset.meta)
            self.preprocessor, self.postprocessor = lerobot_record.make_pre_post_processors(
                policy_cfg=self.cfg.policy,
                pretrained_path=self.cfg.policy.pretrained_path,
                dataset_stats=lerobot_record.rename_stats(warm_dataset.meta.stats, self.cfg.dataset.rename_map),
                preprocessor_overrides={
                    "device_processor": {"device": self.cfg.policy.device},
                    "rename_observations_processor": {"rename_map": self.cfg.dataset.rename_map},
                },
            )
        finally:
            warm_dataset.finalize()

        logger.info("Connecting robot/cameras for profile=%s", profile)
        self.robot.connect()
        self._raw_get_observation = None
        logger.info("Policy runtime warm: profile=%s policy=%s", profile, self.env["POLICY_REPO_ID"])

    def close(self) -> None:
        if getattr(self, "robot", None) is not None and self.robot.is_connected:
            logger.info("Disconnecting warm robot runtime")
            self.robot.disconnect()

    def _dataset_for_request(self, repo_id: str):
        from lerobot.datasets.lerobot_dataset import LeRobotDataset

        cfg = replace(self.cfg.dataset, repo_id=repo_id)
        return LeRobotDataset.create(
            cfg.repo_id,
            cfg.fps,
            root=cfg.root,
            robot_type=self.robot.name,
            features=self.dataset_features,
            use_videos=cfg.video,
            image_writer_processes=cfg.num_image_writer_processes,
            image_writer_threads=cfg.num_image_writer_threads_per_camera * len(self.robot.cameras),
            batch_encoding_size=cfg.video_encoding_batch_size,
            vcodec=cfg.vcodec,
            streaming_encoding=cfg.streaming_encoding,
            encoder_queue_maxsize=cfg.encoder_queue_maxsize,
            encoder_threads=cfg.encoder_threads,
        )

    def _arm_estop_guard(self) -> None:
        if self._raw_get_observation is not None:
            return
        self._raw_get_observation = self.robot.get_observation

        def guarded_get_observation(robot_self):
            if _estop_seen():
                raise EstopError("E-STOP file detected")
            return self._raw_get_observation()

        self.robot.get_observation = MethodType(guarded_get_observation, self.robot)

    def _load_follower_rest_target(self) -> dict[str, float] | None:
        """현재 selected_side 에 맞는 follower rest pose 를 로드.

        반환값은 sync_write 형식(`.pos` 접미사 제거된 모터명 → 위치 dict).
        rest pose JSON 이 없으면 None 을 반환해 rest 이동 단계가 안전하게 skip 되도록.
        """
        side = self.env.get("SELECTED_SIDE")
        if side:
            rest_path = ROOT_DIR / "config" / "lerobot" / f"follower_{side}_rest_pose.json"
        else:
            rest_path = ROOT_DIR / "config" / "lerobot" / "follower_rest_pose.json"

        if not rest_path.is_file():
            logger.warning("Follower rest pose JSON 없음 — rest 이동 skip: %s", rest_path)
            return None
        try:
            data = json.loads(rest_path.read_text())
            return {k.removesuffix(".pos"): float(v) for k, v in data["pose"].items()}
        except Exception as exc:  # noqa: BLE001
            logger.warning("Follower rest pose 로드 실패 — skip: %s", exc)
            return None

    def _goto_follower_rest(self, duration_s: float = 3.0) -> None:
        """ACT 정상 종료 후 follower arm 을 rest pose 로 smoothstep 보간 이동.

        leader 없이 daemon 이 보유한 follower 핸들만 사용 — port lock 충돌 없음.
        rest pose JSON 미설정, present 읽기 실패, E-STOP 감지 시 안전하게 조기 종료.
        """
        if _estop_seen():
            logger.info("E-STOP 감지 — rest pose 이동 skip")
            return

        target = self._load_follower_rest_target()
        if target is None:
            return

        try:
            current = self.robot.bus.sync_read("Present_Position")
        except Exception as exc:  # noqa: BLE001
            logger.warning("Present_Position 읽기 실패 — rest pose skip: %s", exc)
            return

        common = [k for k in target if k in current]
        if not common:
            logger.warning("rest target/present 공통 모터 없음 — skip")
            return

        steps = max(30, int(duration_s * 30))  # 30 Hz
        logger.info("Follower rest pose 이동 시작 (duration=%.1fs, motors=%d)", duration_s, len(common))
        for i in range(1, steps + 1):
            if _estop_seen():
                logger.warning("rest 이동 중 E-STOP 감지 — 중단")
                return
            t = i / steps
            smooth = t * t * (3.0 - 2.0 * t)  # smoothstep ease-in-out
            goal = {
                k: float(current[k]) + (target[k] - float(current[k])) * smooth
                for k in common
            }
            try:
                self.robot.bus.sync_write("Goal_Position", goal)
            except Exception as exc:  # noqa: BLE001
                logger.warning("rest sync_write 실패 — 중단: %s", exc)
                return
            time.sleep(duration_s / steps)
        # 이동 완료 후 Goal=Present 로 정렬 — snap-back 방지
        # (docs/bug/lerobot/001_aux_camera_arm_snap_back.md 참고)
        if _estop_seen():
            logger.warning("rest 완료 직후 E-STOP 감지 — finalize skip")
            return
        try:
            present = self.robot.bus.sync_read("Present_Position")
            self.robot.bus.sync_write("Goal_Position", present)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Goal=Present 동기화 실패 — 무시: %s", exc)
        logger.info("Follower rest pose 도달")

    def run(self, task_id: str = "daemon") -> dict[str, str]:
        if _estop_seen():
            return {"status": "estop"}

        from lerobot.datasets.video_utils import VideoEncodingManager
        from lerobot.scripts import lerobot_record

        self._arm_estop_guard()
        repo_id = _make_dataset_repo_id(self.env, task_id)
        dataset = self._dataset_for_request(repo_id)
        events = {"stop_recording": False, "exit_early": False, "rerecord_episode": False}
        try:
            with VideoEncodingManager(dataset):
                lerobot_record.record_loop(
                    robot=self.robot,
                    events=events,
                    fps=self.cfg.dataset.fps,
                    teleop_action_processor=self.teleop_action_processor,
                    robot_action_processor=self.robot_action_processor,
                    robot_observation_processor=self.robot_observation_processor,
                    teleop=None,
                    policy=self.policy,
                    preprocessor=self.preprocessor,
                    postprocessor=self.postprocessor,
                    dataset=dataset,
                    control_time_s=self.cfg.dataset.episode_time_s,
                    single_task=self.cfg.dataset.single_task,
                    display_data=self.cfg.display_data,
                    display_compressed_images=self.cfg.display_compressed_images,
                )
                if _estop_seen():
                    return {"status": "estop"}
                dataset.save_episode()
            # ACT 정상 종료 → follower arm rest pose 로 복귀 (idle 자세 정렬)
            # 실패해도 ACT 성공 결과는 유지 — 예외는 로그만 남기고 done 반환
            try:
                self._goto_follower_rest()
            except Exception:  # noqa: BLE001
                logger.exception("rest pose 이동 중 예외 — done 반환은 유지")
            return {"status": "done", "dataset_repo_id": repo_id}
        except EstopError:
            events["exit_early"] = True
            return {"status": "estop"}
        except Exception as exc:  # noqa: BLE001
            # 실패 시 로봇 상태 미지 — 자동 rest 이동 안 함 (운영자 수동 개입 필요)
            logger.exception("Policy run failed")
            return {"status": "error", "msg": f"{type(exc).__name__}: {exc}"}
        finally:
            dataset.finalize()


class DaemonState:
    def __init__(self) -> None:
        self.runtime: PolicyRuntime | None = None
        self.lock = asyncio.Lock()
        self._run_lock = asyncio.Lock()  # policy 동시 실행 방지
        self.ready = asyncio.Event()  # set=runtime 준비 완료, clear=초기화 중/종료

    async def get_runtime(self, profile: str) -> PolicyRuntime:
        async with self.lock:
            if self.runtime is not None and self.runtime.profile == profile:
                return self.runtime
            if self.runtime is not None:
                self.ready.clear()  # 교체 중 스트리밍 일시 중단
                self.runtime.close()
            self.runtime = await asyncio.to_thread(PolicyRuntime, profile)
            self.ready.set()
            return self.runtime

    async def close(self) -> None:
        async with self.lock:
            if self.runtime is not None:
                self.ready.clear()
                await asyncio.to_thread(self.runtime.close)
                self.runtime = None


async def _handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, state: DaemonState) -> None:
    try:
        raw = await asyncio.wait_for(reader.readline(), timeout=5.0)
        request = json.loads(raw.decode())
        if request.get("action") != "run":
            response: dict[str, Any] = {"status": "error", "msg": "unsupported action"}
        else:
            profile = str(request.get("policy_name") or request.get("profile") or os.environ.get("POLICY_DAEMON_PROFILE", "buds_left"))
            task_id = str(request.get("task_id") or "daemon")
            runtime = await state.get_runtime(profile)
            async with state._run_lock:
                response = await asyncio.to_thread(runtime.run, task_id)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Socket request failed")
        response = {"status": "error", "msg": f"{type(exc).__name__}: {exc}"}

    writer.write(json.dumps(response, ensure_ascii=False).encode() + b"\n")
    await writer.drain()
    writer.close()
    await writer.wait_closed()


async def _idle_stream_loop(state: DaemonState, upload_q, interval: float = 0.2) -> None:
    """데몬 idle 중 카메라 프레임을 BE로 5fps 전송."""
    import cv2
    from vision.be_uploader import enqueue_frame
    try:
        from lerobot.cameras.configs import ColorMode
    except ImportError:
        ColorMode = None

    while True:
        try:
            await state.ready.wait()
            runtime = state.runtime
            if runtime is None or not getattr(runtime.robot, "is_connected", False):
                await asyncio.sleep(0.5)
                continue

            for cam_name, cam_obj in list(runtime.robot.cameras.items()):
                camera_id = _CAM_ID_MAP.get(cam_name)
                if not camera_id:
                    continue
                read_fn = getattr(cam_obj, "read_latest", None)
                if not callable(read_fn):
                    read_fn = cam_obj.read
                frame = await asyncio.to_thread(read_fn)
                if not state.ready.is_set():
                    break
                raw_mode = getattr(cam_obj, "color_mode", None)
                mode = getattr(raw_mode, "value", raw_mode)
                if str(mode).strip().lower() == "rgb":
                    frame = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)
                enqueue_frame(upload_q, camera_id, frame)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("idle stream error")
        await asyncio.sleep(interval)


async def _joint_stream_loop(state: DaemonState, interval: float = 0.05) -> None:
    """데몬 idle/run 중 관절 각도를 로컬 WS 9000으로 20Hz 전송 (FE 릴레이)."""
    import websockets
    from datetime import datetime, timezone

    ws_uri = "ws://127.0.0.1:9000/ws"

    while True:
        try:
            await state.ready.wait()
            runtime = state.runtime
            if runtime is None or not getattr(runtime.robot, "is_connected", False):
                await asyncio.sleep(0.5)
                continue

            async with websockets.connect(ws_uri) as ws:
                logger.info(f"Joint stream connected to {ws_uri}")
                last_hb_time = 0.0

                while True:
                    await state.ready.wait()
                    runtime = state.runtime
                    if runtime is None or not getattr(runtime.robot, "is_connected", False):
                        break # 연결 끊김 시 재접속

                    try:
                        # bus 접근 동기화 (sync_read)
                        present = await asyncio.to_thread(runtime.robot.bus.sync_read, "Present_Position")

                        angles = [
                            float(present.get("shoulder_pan", 0.0)),
                            float(present.get("shoulder_lift", 0.0)),
                            float(present.get("elbow_flex", 0.0)),
                            float(present.get("wrist_flex", 0.0)),
                            float(present.get("wrist_roll", 0.0)),
                            0.0
                        ]
                        gripper = float(present.get("gripper", 0.0))

                        arm_side = runtime.env.get("SELECTED_SIDE", "left")

                        joint_data = {
                            "left": {"angles": [0.0]*6, "gripper": 0.0},
                            "right": {"angles": [0.0]*6, "gripper": 0.0}
                        }

                        joint_data[arm_side] = {
                            "angles": angles,
                            "gripper": gripper
                        }

                        payload = {
                            "type": "joint_state",
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                            "data": joint_data
                        }

                        await ws.send(json.dumps(payload, ensure_ascii=False))
                    except Exception:
                        pass

                    # watchdog(10초 타임아웃) 회피용 heartbeat 5초마다 전송
                    now = asyncio.get_event_loop().time()
                    if now - last_hb_time >= 5.0:
                        try:
                            await ws.send(json.dumps({"type": "heartbeat"}, ensure_ascii=False))
                        except Exception:
                            pass
                        last_hb_time = now

                    await asyncio.sleep(interval)
                    
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.debug(f"Joint stream ws connection error: {e}")
            await asyncio.sleep(2.0)


async def async_main() -> int:
    _install_safety_patches()
    state = DaemonState()
    # profile = os.environ.get("POLICY_DAEMON_PROFILE", "buds_left")
    profile = os.environ.get("POLICY_DAEMON_PROFILE", "desk_clear_left")
    await state.get_runtime(profile)

    be_url = os.environ.get("IDLE_STREAM_BE_URL", "")
    if not be_url:
        host = os.environ.get("BACKEND_HOST", "127.0.0.1")
        be_url = f"http://{host}:8000"
    from vision.be_uploader import start_upload_worker
    upload_q = start_upload_worker(be_url)
    stream_task = asyncio.create_task(_idle_stream_loop(state, upload_q))
    joint_stream_task = asyncio.create_task(_joint_stream_loop(state))
    logger.info("Idle streaming → %s", be_url)

    if SOCKET_PATH.exists():
        SOCKET_PATH.unlink()
    server = await asyncio.start_unix_server(lambda r, w: _handle_client(r, w, state), path=str(SOCKET_PATH))
    logger.info("Policy daemon listening on %s", SOCKET_PATH)
    try:
        async with server:
            await server.serve_forever()
    finally:
        stream_task.cancel()
        joint_stream_task.cancel()
        try:
            await stream_task
        except asyncio.CancelledError:
            pass
        try:
            await joint_stream_task
        except asyncio.CancelledError:
            pass
        server.close()
        await server.wait_closed()
        await state.close()
        if SOCKET_PATH.exists():
            SOCKET_PATH.unlink()
    return 0


def main() -> int:
    if not _env_flag("POLICY_DAEMON", True):
        logger.info("POLICY_DAEMON=off; exiting without starting daemon")
        return 0
    try:
        return asyncio.run(async_main())
    except KeyboardInterrupt:
        logger.info("Policy daemon interrupted")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
