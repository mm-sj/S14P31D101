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

SOCKET_PATH = Path(os.environ.get("POLICY_DAEMON_SOCKET", "/tmp/policy_daemon.sock"))
ESTOP_FILE = Path("/tmp/.estop")
ROOT_DIR = Path(__file__).resolve().parents[3]  # embedded/
LEGACY_ESTOP_FILE = ROOT_DIR.parent / ".estop"
RUNTIME_DIR = Path(__file__).resolve().parent

# lerobot/utils/constants.py가 HF_LEROBOT_CALIBRATION을 import time에 읽고 frozen.
# _install_safety_patches() → record_with_safety → lerobot import 전에 설정 필수.
os.environ.setdefault("HF_LEROBOT_CALIBRATION", str(ROOT_DIR / "calibration" / "lerobot" / "shared"))

_CAM_ID_MAP: dict[str, str] = {
    # 단팔 모드 (so_follower 키)
    "wrist_left":  "arm-left",
    "wrist_right": "arm-right",
    "front":       "top",
    # 양팔 모드 (bi_so_follower 자식 arm 의 카메라 키에 left_/right_ prefix 부여한 것)
    "left_front":  "top",
    "left_wrist":  "arm-left",
    "right_wrist": "arm-right",
}


def _iterate_robot_cameras(robot):
    """bi_so_follower 양팔 카메라를 prefix 붙여 unique key 로 iterate.

    bi_so_follower.cameras (line 66) 의 flat merge 는 'wrist' 키 충돌로 한쪽이
    덮어쓰임. left_arm.cameras / right_arm.cameras 를 분리 iterate 해서 충돌 회피.
    """
    if hasattr(robot, "left_arm") and hasattr(robot, "right_arm"):
        for cam_name, cam_obj in robot.left_arm.cameras.items():
            yield f"left_{cam_name}", cam_obj
        for cam_name, cam_obj in robot.right_arm.cameras.items():
            yield f"right_{cam_name}", cam_obj
    else:
        # SOFollower fallback
        for cam_name, cam_obj in robot.cameras.items():
            yield cam_name, cam_obj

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
    # 시연용 임시 — watchdog 의 .estop 자동 생성을 daemon 이 무시
    # return ESTOP_FILE.exists() or LEGACY_ESTOP_FILE.exists()
    return False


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


def _build_bi_so_cameras(env: dict[str, str]) -> tuple[str, str]:
    """양팔 bi_so_follower 용 (left_cameras_json, right_cameras_json) 생성.

    Q1+Q2 결정: daemon 은 ARM_SIDE 와 무관하게 항상 bi_so_follower 사용.
    bi_so_follower 가 자식 arm 의 카메라 키 앞에 left_/right_ prefix 자동 부여.
      - left_arm.cameras["front"]  → bi_so_follower 가 "left_front" 로 노출
      - left_arm.cameras["wrist"]  → "left_wrist"
      - right_arm.cameras["wrist"] → "right_wrist"
    이후 lerobot_camera_adapter.LEROBOT_TO_DAEMON_ID 가 SHM 매핑.

    ARM_SIDE 별 카메라 활성:
      - ARM_SIDE=left : left {front, wrist}, right {}
      - ARM_SIDE=right: left {front},        right {wrist}
      - ARM_SIDE=both : left {front, wrist}, right {wrist}
    """
    arm_side = env.get("ARM_SIDE", "left")
    if arm_side not in ("left", "right", "both"):
        raise RuntimeError(f"unsupported ARM_SIDE for camera builder: {arm_side!r}")

    front_serial = _resolve_realsense_serial(env.get("EVAL_FRONT_SERIAL", "auto"))
    wrist_left = env.get("EVAL_WRIST_LEFT_DEVICE", "")
    wrist_right = env.get("EVAL_WRIST_RIGHT_DEVICE", "")

    need_wrist_left = arm_side in ("left", "both")
    need_wrist_right = arm_side in ("right", "both")
    if need_wrist_left and not wrist_left:
        raise RuntimeError("EVAL_WRIST_LEFT_DEVICE is required for ARM_SIDE=left|both")
    if need_wrist_right and not wrist_right:
        raise RuntimeError("EVAL_WRIST_RIGHT_DEVICE is required for ARM_SIDE=right|both")

    # 카메라 chunk 빌더 (중복 제거)
    def _front_chunk() -> str:
        return (
            f'front: {{type: intelrealsense, serial_number_or_name: "{front_serial}", '
            f'width: {env.get("EVAL_FRONT_WIDTH", "640")}, height: {env.get("EVAL_FRONT_HEIGHT", "480")}, '
            f'fps: {env.get("EVAL_FRONT_FPS", "15")}, warmup_s: {env.get("EVAL_FRONT_WARMUP_S", "1")}, '
            f'use_depth: {_bool_text(env.get("EVAL_FRONT_USE_DEPTH"), False)}}}'
        )

    def _wrist_chunk(device: str, prefix: str) -> str:
        return (
            f'wrist: {{type: opencv, index_or_path: "{device}", '
            f'width: {env.get(f"EVAL_WRIST_{prefix}_WIDTH", "640")}, height: {env.get(f"EVAL_WRIST_{prefix}_HEIGHT", "480")}, '
            f'fps: {env.get(f"EVAL_WRIST_{prefix}_FPS", "30")}, warmup_s: {env.get(f"EVAL_WRIST_{prefix}_WARMUP_S", "1")}, '
            f'fourcc: "{env.get(f"EVAL_WRIST_{prefix}_FOURCC", "MJPG")}", backend: {env.get(f"EVAL_WRIST_{prefix}_BACKEND", "200")}}}'
        )

    # left_arm cameras (front 는 모든 모드에서 left_arm 에 등록 — SO-ARM101 HW 컨벤션)
    left_parts = [_front_chunk()]
    if need_wrist_left:
        left_parts.append(_wrist_chunk(wrist_left, "LEFT"))
    left_cams = "{ " + ", ".join(left_parts) + " }"

    # right_arm cameras
    right_parts = []
    if need_wrist_right:
        right_parts.append(_wrist_chunk(wrist_right, "RIGHT"))
    right_cams = "{ " + ", ".join(right_parts) + " }"

    return left_cams, right_cams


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
    """bi_so_follower 용 lerobot-record CLI 인자 생성.

    Q1+Q2: daemon 은 ARM_SIDE 와 무관하게 항상 bi_so_follower 빌드 → robot 재빌드 없는 hot-swap.
    28_record_bimanual_task_session.sh:335-360 의 CLI 패턴 참고.
    """
    left_cams, right_cams = _build_bi_so_cameras(env)

    arm_left_port = env.get("ARM_LEFT_ROBOT_PORT", "")
    arm_right_port = env.get("ARM_RIGHT_ROBOT_PORT", "")
    if not arm_left_port or not arm_right_port:
        raise RuntimeError("ARM_LEFT_ROBOT_PORT and ARM_RIGHT_ROBOT_PORT required (set in robot.env)")

    # 28_record_bimanual_task_session.sh 의 default 와 동일.
    # calibration 파일 bimanual_follower_left.json / bimanual_follower_right.json 와 매핑.
    bimanual_id = env.get("BIMANUAL_FOLLOWER_ID", "bimanual_follower")

    args = [
        "--robot.type=bi_so_follower",
        f"--robot.id={bimanual_id}",
        f"--robot.left_arm_config.port={arm_left_port}",
        f"--robot.right_arm_config.port={arm_right_port}",
        "--robot.left_arm_config.use_degrees=true",
        "--robot.right_arm_config.use_degrees=true",
        f"--robot.left_arm_config.cameras={left_cams}",
        f"--robot.right_arm_config.cameras={right_cams}",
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
        args.append(f"--robot.left_arm_config.max_relative_target={env['MAX_RELATIVE_TARGET']}")
        args.append(f"--robot.right_arm_config.max_relative_target={env['MAX_RELATIVE_TARGET']}")
    if env.get("EVAL_DATASET_ROOT"):
        args.append(f"--dataset.root={env['EVAL_DATASET_ROOT']}")
    if env.get("DISPLAY_DATA"):
        args.append(f"--display_data={env['DISPLAY_DATA']}")
    return args


class ArmSideMismatch(ValueError):
    """ARM_SIDE env 선언 vs policy/dataset 실측 schema 불일치."""


# SO-ARM101 표준 모터 6개 — bridge / dataset features 와 동일 소스
_SO_ARM_MOTORS = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper")

# 허용 schema 3종 — daemon 이 받아주는 dataset key 집합 (exact match)
ALLOWED_STATE_NAMES: dict[str, set[str]] = {
    "left":  {f"{m}.pos" for m in _SO_ARM_MOTORS},
    "right": {f"{m}.pos" for m in _SO_ARM_MOTORS},
    "both":  ({f"left_{m}.pos"  for m in _SO_ARM_MOTORS}
              | {f"right_{m}.pos" for m in _SO_ARM_MOTORS}),
}
ALLOWED_ACTION_NAMES: dict[str, set[str]] = ALLOWED_STATE_NAMES  # 같은 룰


def validate_arm_side(arm_side: str, policy, ds_meta) -> None:
    """ARM_SIDE env vs policy/dataset 실측 schema **exact match** 검증.

    v4.2 Codex Q3 fix: 휴리스틱 (state_dim >= 12) 폐기. dataset 의 motor 이름
    집합으로 정확히 비교 → custom 12D 단팔, prefix 누락 양팔 등 false positive
    차단. 불일치 시 ArmSideMismatch fail-fast.

    Args:
        arm_side: env 선언값 ("left" | "right" | "both")
        policy:   make_policy() 결과
        ds_meta:  warm_dataset.meta (motor names 의 진실 소스)
    """
    if arm_side not in ALLOWED_STATE_NAMES:
        raise ArmSideMismatch(f"ARM_SIDE={arm_side!r} 지원 안 함 (left|right|both 만)")

    try:
        state_names = set(ds_meta.features["observation.state"]["names"])
        action_names = set(ds_meta.features["action"]["names"])
    except (KeyError, TypeError) as exc:
        raise ArmSideMismatch(f"ds_meta.features 에서 names 추출 실패: {exc}")

    expected_state = ALLOWED_STATE_NAMES[arm_side]
    expected_action = ALLOWED_ACTION_NAMES[arm_side]

    if state_names != expected_state:
        raise ArmSideMismatch(
            f"ARM_SIDE={arm_side} 와 dataset observation.state.names 불일치.\n"
            f"  expected: {sorted(expected_state)}\n"
            f"  got:      {sorted(state_names)}"
        )
    if action_names != expected_action:
        raise ArmSideMismatch(
            f"ARM_SIDE={arm_side} 와 dataset action.names 불일치.\n"
            f"  expected: {sorted(expected_action)}\n"
            f"  got:      {sorted(action_names)}"
        )

    # 카메라 키 sanity 체크
    image_keys = {k for k in policy.config.input_features if k.startswith("observation.images.")}
    has_prefix = any(
        k.split("observation.images.")[1].startswith(("left_", "right_"))
        for k in image_keys
    )
    if arm_side == "both" and not has_prefix:
        raise ArmSideMismatch(
            f"ARM_SIDE=both 인데 카메라 키에 left_/right_ prefix 없음: {sorted(image_keys)}"
        )
    if arm_side in ("left", "right") and has_prefix:
        raise ArmSideMismatch(
            f"ARM_SIDE={arm_side} 인데 카메라 키에 prefix 있음: {sorted(image_keys)}"
        )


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
        # Q1+Q2: daemon 은 항상 bi_so_follower 사용 → _config_args 가 내부에서
        # _build_bi_so_cameras 호출. 기존 ROBOT_CAMERAS env 할당은 제거 (불필요).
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
        # v4.2 Codex Q2 fix: dataset_features 를 ARM_SIDE 별 bridge-facing schema 로 빌드.
        # swap_policy 가 같은 헬퍼 재호출 (Phase 5).
        self.dataset_features = self._build_dataset_features(self.env["ARM_SIDE"])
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
            # v4.2 Codex Q3 fix: ARM_SIDE 실측 schema exact match 검증 (fail-fast)
            validate_arm_side(self.env["ARM_SIDE"], self.policy, warm_dataset.meta)
            self.preprocessor, self.postprocessor = lerobot_record.make_pre_post_processors(
                policy_cfg=self.cfg.policy,
                pretrained_path=self.cfg.policy.pretrained_path,
                dataset_stats=lerobot_record.rename_stats(warm_dataset.meta.stats, self.cfg.dataset.rename_map),
                preprocessor_overrides={
                    "device_processor": {"device": self.cfg.policy.device},
                    "rename_observations_processor": {"rename_map": self.cfg.dataset.rename_map},
                },
            )
            # v4.2 Codex Q4 fix: boot 시점에도 reset 3종 호출 (run_inference 가 매 episode 시작 시
            # 다시 호출하지만, 명시적으로 cold-start 상태 보장)
            self.policy.reset()
            self.preprocessor.reset()
            self.postprocessor.reset()
        finally:
            warm_dataset.finalize()

        logger.info("Connecting robot/cameras for profile=%s", profile)
        self.robot.connect()
        self._raw_get_observation = None

        # Phase 4: bridge 생성 (ARM_SIDE 따라 PassthroughBridge or SingleArmBridge)
        from bridge import make_bridge
        self.bridge = make_bridge(self.env["ARM_SIDE"])

        logger.info("Policy runtime warm: profile=%s policy=%s arm_side=%s",
                    profile, self.env["POLICY_REPO_ID"], self.env["ARM_SIDE"])

    def _build_dataset_features(self, arm_side: str) -> dict:
        """ARM_SIDE 별 bridge-facing dataset features 빌드 (v4.2 Codex Q2 fix).

        bi_so_follower 의 raw observation/action features 는 `left_xxx`/`right_xxx`
        prefix 가 붙어있음. 단팔 정책은 unprefixed schema 를 기대하므로 prefix 제거
        + 카메라 키 rename 필요.

        - arm_side='both' : raw features 그대로 (passthrough)
        - arm_side='left' : left_* 키만 남기고 prefix 떼기 + 카메라 키 rename
        - arm_side='right': right_* 키만 + front 카메라 (left_front → front)
        """
        from lerobot.scripts import lerobot_record

        # 카메라 키 rename (Phase 4 bridge.py 의 CAM_BIMANUAL_TO_SINGLE 와 동일 규칙)
        cam_rename_map = {
            "left":  {"left_front": "front",  "left_wrist": "wrist_left"},
            "right": {"left_front": "front",  "right_wrist": "wrist_right"},
        }

        def _transform_single(features: dict, side: str) -> dict:
            cam_rename = cam_rename_map[side]
            prefix = f"{side}_"
            result = {}
            for key, value in features.items():
                if key in cam_rename:
                    result[cam_rename[key]] = value
                elif key.startswith(prefix):
                    result[key[len(prefix):]] = value
                # else: 반대편 키는 drop
            return result

        if arm_side == "both":
            obs_features = self.robot.observation_features
            action_features = self.robot.action_features
        elif arm_side in ("left", "right"):
            obs_features = _transform_single(self.robot.observation_features, arm_side)
            action_features = _transform_single(self.robot.action_features, arm_side)
        else:
            raise ValueError(f"unknown ARM_SIDE: {arm_side!r}")

        return lerobot_record.combine_feature_dicts(
            lerobot_record.aggregate_pipeline_dataset_features(
                pipeline=self.teleop_action_processor,
                initial_features=lerobot_record.create_initial_features(action=action_features),
                use_videos=self.cfg.dataset.video,
            ),
            lerobot_record.aggregate_pipeline_dataset_features(
                pipeline=self.robot_observation_processor,
                initial_features=lerobot_record.create_initial_features(observation=obs_features),
                use_videos=self.cfg.dataset.video,
            ),
        )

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
        from inference_loop import run_inference

        self._arm_estop_guard()
        # 정책 시작 전 follower arm 을 rest pose 로 이동 (S14P31D101-363 fix).
        # idle → movie 등 모드 전환 시 팔이 임의 자세에 있으면 첫 프레임에서
        # 극단적 position 명령 → MAX_RELATIVE_TARGET 으로 clamp 되더라도
        # 물리적 한계 방향으로 누적 이동 → Dynamixel fault 유발.
        # rest pose 에서 시작하면 정책이 학습 시작 자세와 유사한 상태에서 동작.
        # 실패해도 run 은 계속 진행 (rest pose JSON 미설정 케이스 포함).
        try:
            self._goto_follower_rest(duration_s=2.0)
        except Exception:  # noqa: BLE001
            logger.warning("Pre-run rest pose 이동 실패 — 그대로 inference 시작")
        repo_id = _make_dataset_repo_id(self.env, task_id)

        dataset = self._dataset_for_request(repo_id)
        try:
            with VideoEncodingManager(dataset):
                # v4.2 Phase 4: record_loop 우회. bridge 통합 inference_loop 사용.
                # policy/pre/post.reset() 은 run_inference 내부에서 호출.
                result = run_inference(
                    robot=self.robot,
                    policy=self.policy,
                    bridge=self.bridge,
                    preprocessor=self.preprocessor,
                    postprocessor=self.postprocessor,
                    robot_observation_processor=self.robot_observation_processor,
                    robot_action_processor=self.robot_action_processor,
                    dataset=dataset,
                    fps=self.cfg.dataset.fps,
                    control_time_s=self.cfg.dataset.episode_time_s,
                    single_task=self.cfg.dataset.single_task,
                    estop_check=_estop_seen,
                )
                if result["status"] == "estop":
                    return result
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
        # Phase 7: 멀티 정책 GPU 캐시. profile → cache entry
        # entry = {policy, preprocessor, postprocessor, bridge, env, cfg, dataset_features, profile}
        # 캐시 hit 시 instant pointer rebind (<50ms). miss 시 cold load (1~3s) + 캐시 저장.
        self.policy_cache: dict[str, dict] = {}

    async def get_runtime(self, profile: str) -> PolicyRuntime:
        """boot 또는 robot 자체를 새로 빌드해야 하는 경우 (cold start)."""
        async with self.lock:
            if self.runtime is not None and self.runtime.profile == profile:
                return self.runtime
            if self.runtime is not None:
                self.ready.clear()
                self.runtime.close()
            self.runtime = await asyncio.to_thread(PolicyRuntime, profile)
            self.ready.set()
            return self.runtime

    def _snapshot_runtime(self) -> dict:
        """Phase 7: 현재 runtime 의 swap 가능 상태를 캐시 entry 로 추출.

        호출자가 self.lock 을 보유한 상태여야 함 (이 메서드는 lock 안 잡음).
        """
        rt = self.runtime
        if rt is None:
            raise RuntimeError("runtime not initialized")
        return {
            "policy":           rt.policy,
            "preprocessor":     rt.preprocessor,
            "postprocessor":    rt.postprocessor,
            "bridge":           rt.bridge,
            "env":              rt.env,
            "cfg":              rt.cfg,
            "dataset_features": rt.dataset_features,
            "profile":          rt.profile,
        }

    async def _load_to_cache(self, profile: str) -> dict:
        """Phase 7: profile 의 정책/processor 를 GPU 에 cold load → 캐시 entry 반환.

        기존 swap_policy 의 Step 1~8 추출. robot 은 변경 X (그대로 사용).
        호출자가 self.lock 을 보유한 상태여야 함.

        swap 순서 (Codex Q2 BLOCKER fix — 절대 순서 바꾸지 말 것):
          Step 1. 새 profile env 로드
          Step 2. 새 cfg 파싱
          Step 3. _build_dataset_features 로 bridge-facing features 재계산
          Step 4. warm_dataset 생성 (Step 3 features 적용)
          Step 5. make_policy(cfg, ds_meta=warm_dataset.meta)
          Step 6. validate_arm_side (policy/dataset schema 실측 ↔ ARM_SIDE)
          Step 7. make_pre_post_processors
          Step 8. new_policy.reset() / pre.reset() / post.reset()
        """
        from lerobot.datasets.lerobot_dataset import LeRobotDataset
        from lerobot.scripts import lerobot_record
        from bridge import make_bridge

        if self.runtime is None:
            raise RuntimeError("runtime not initialized — boot first")
        runtime = self.runtime

        # S14P31D101-363: VRAM 측정 (캐시 사이징 검증용)
        vram_before_mb = 0.0
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.synchronize()
                vram_before_mb = torch.cuda.memory_allocated() / 1024**2
        except Exception:
            pass

        # Step 1. 새 profile env 로드
        new_env = _load_runtime_env(profile)
        # Step 2. 신규 cfg 파싱 (robot 재빌드 X — CLI 인자만 만듦)
        warm_repo_id = _make_dataset_repo_id(new_env, "daemon_warm_cache")
        new_cfg = _parse_record_config(_config_args(new_env, warm_repo_id))
        # Step 3. dataset_features 재계산 (단팔↔양팔 schema 다름)
        new_features = runtime._build_dataset_features(new_env["ARM_SIDE"])

        # Step 4. warm_dataset 생성 (새 features 적용)
        warm_dataset = await asyncio.to_thread(
            LeRobotDataset.create,
            new_cfg.dataset.repo_id, new_cfg.dataset.fps,
            root=new_cfg.dataset.root,
            robot_type=runtime.robot.name,
            features=new_features,
            use_videos=new_cfg.dataset.video,
            image_writer_processes=new_cfg.dataset.num_image_writer_processes,
            image_writer_threads=new_cfg.dataset.num_image_writer_threads_per_camera * len(runtime.robot.cameras),
            batch_encoding_size=new_cfg.dataset.video_encoding_batch_size,
            vcodec=new_cfg.dataset.vcodec,
            streaming_encoding=new_cfg.dataset.streaming_encoding,
            encoder_queue_maxsize=new_cfg.dataset.encoder_queue_maxsize,
            encoder_threads=new_cfg.dataset.encoder_threads,
        )
        try:
            # Step 5. make_policy (Step 4 의 ds_meta 사용)
            new_policy = await asyncio.to_thread(
                lerobot_record.make_policy, new_cfg.policy, ds_meta=warm_dataset.meta
            )
            # Step 6. validate_arm_side (fail-fast)
            validate_arm_side(new_env["ARM_SIDE"], new_policy, warm_dataset.meta)
            # Step 7. make_pre_post_processors
            new_pre, new_post = lerobot_record.make_pre_post_processors(
                policy_cfg=new_cfg.policy,
                pretrained_path=new_cfg.policy.pretrained_path,
                dataset_stats=lerobot_record.rename_stats(
                    warm_dataset.meta.stats, new_cfg.dataset.rename_map
                ),
                preprocessor_overrides={
                    "device_processor": {"device": new_cfg.policy.device},
                    "rename_observations_processor": {"rename_map": new_cfg.dataset.rename_map},
                },
            )
            # Step 8. reset 3종 (ACT _action_queue + temporal_ensembler 통합 reset)
            new_policy.reset()
            new_pre.reset()
            new_post.reset()
        finally:
            warm_dataset.finalize()

        # S14P31D101-363: VRAM 측정 — 이 모델 로드로 GPU 가 정확히 몇 MB 증가했는지
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.synchronize()
                vram_after_mb = torch.cuda.memory_allocated() / 1024**2
                logger.info(
                    "VRAM[%s] +%.0f MB (total %.0f MB)",
                    profile, vram_after_mb - vram_before_mb, vram_after_mb,
                )
        except Exception:
            pass

        return {
            "policy":           new_policy,
            "preprocessor":     new_pre,
            "postprocessor":    new_post,
            "bridge":           make_bridge(new_env["ARM_SIDE"]),
            "env":              new_env,
            "cfg":              new_cfg,
            "dataset_features": new_features,
            "profile":          profile,
        }

    async def preload(self, profiles: list[str] | None = None) -> dict:
        """Phase 7: boot 직후 시연용 정책 N 개를 GPU 캐시에 미리 로드.

        - default profile (runtime.profile) 은 자동으로 snapshot 으로 캐시 등록
        - 추가 profiles 는 _load_to_cache 로 cold load
        - 각 profile 의 load 실패는 isolated — 다른 profile 로드는 계속 시도

        반환: {profile: status_str, ...}
        """
        if profiles is None:
            profiles = []

        async with self.lock:
            if self.runtime is None:
                return {"_error": "runtime not initialized"}

            results: dict[str, str] = {}

            # default 는 이미 PolicyRuntime.__init__ 에서 GPU 에 있음 — snapshot 으로 등록
            current_profile = self.runtime.profile
            if current_profile not in self.policy_cache:
                self.policy_cache[current_profile] = self._snapshot_runtime()
                results[current_profile] = "snapshot (already loaded)"
            else:
                results[current_profile] = "already cached"

            # 추가 profiles cold load
            for profile in profiles:
                if profile == current_profile:
                    continue
                if profile in self.policy_cache:
                    results[profile] = "already cached"
                    continue
                try:
                    t0 = time.perf_counter()
                    cached = await self._load_to_cache(profile)
                    elapsed_ms = (time.perf_counter() - t0) * 1000
                    self.policy_cache[profile] = cached
                    results[profile] = f"loaded ({elapsed_ms:.0f}ms)"
                    logger.info("Preloaded policy: %s (%.0fms)", profile, elapsed_ms)
                except ArmSideMismatch as exc:
                    results[profile] = f"arm_side_mismatch: {exc}"
                    logger.warning("Preload %s ARM_SIDE mismatch: %s", profile, exc)
                except Exception as exc:  # noqa: BLE001
                    results[profile] = f"error: {type(exc).__name__}: {exc}"
                    logger.exception("Preload %s failed", profile)

            return results

    async def swap_policy(self, profile: str) -> dict:
        """Phase 7: 캐시 hit/miss 분기. robot disconnect 없이 policy/processor 만 교체.

        - hit:  pointer rebind 만 (~수십 ms)
        - miss: _load_to_cache + 캐시 저장 + rebind (1~3 초)
        - same profile (current): no-op

        반환: {status, profile, arm_side, cache: "hit"|"miss"|"current", swap_ms}
        """
        async with self.lock:
            if self.runtime is None:
                return {"status": "error", "msg": "runtime not initialized — boot first"}

            # 동일 profile 호출 — no-op
            if profile == self.runtime.profile:
                return {
                    "status": "loaded",
                    "profile": profile,
                    "arm_side": self.runtime.env["ARM_SIDE"],
                    "cache": "current",
                    "swap_ms": 0,
                }

            self.ready.clear()  # swap 중 inference/telemetry 차단
            t0 = time.perf_counter()
            try:
                # cache hit / miss 결정
                if profile in self.policy_cache:
                    cache_status = "hit"
                    cached = self.policy_cache[profile]
                else:
                    cache_status = "miss"
                    try:
                        cached = await self._load_to_cache(profile)
                        self.policy_cache[profile] = cached
                    except ArmSideMismatch as exc:
                        logger.warning("swap_policy ARM_SIDE mismatch: %s", exc)
                        return {"status": "error", "reason": "arm_side_mismatch", "msg": str(exc)}
                    except Exception as exc:  # noqa: BLE001
                        logger.exception("swap_policy cold load failed")
                        return {"status": "error", "reason": type(exc).__name__, "msg": str(exc)}

                # 현재 runtime 상태가 캐시에 없으면 보관 (방어적 — preload 안 됐을 때)
                runtime = self.runtime
                original_profile = runtime.profile
                original_arm_side = runtime.env["ARM_SIDE"]
                if original_profile not in self.policy_cache:
                    self.policy_cache[original_profile] = self._snapshot_runtime()

                # atomic pointer rebind (robot 그대로!)
                runtime.policy = cached["policy"]
                runtime.preprocessor = cached["preprocessor"]
                runtime.postprocessor = cached["postprocessor"]
                runtime.bridge = cached["bridge"]
                runtime.env = cached["env"]
                runtime.cfg = cached["cfg"]
                runtime.dataset_features = cached["dataset_features"]
                runtime.profile = cached["profile"]

                # rebind 직후 reset 3종 (cache hit 시에도 이전 inference stateful 잔재 정리)
                runtime.policy.reset()
                runtime.preprocessor.reset()
                runtime.postprocessor.reset()

                elapsed_ms = (time.perf_counter() - t0) * 1000
                logger.info(
                    "Policy swap: %s → %s (%s, %.1fms, arm_side: %s → %s)",
                    original_profile, profile, cache_status, elapsed_ms,
                    original_arm_side, cached["env"]["ARM_SIDE"],
                )
                return {
                    "status":   "loaded",
                    "profile":  profile,
                    "arm_side": cached["env"]["ARM_SIDE"],
                    "cache":    cache_status,
                    "swap_ms":  round(elapsed_ms, 1),
                }
            finally:
                self.ready.set()

    def cached_profiles(self) -> list[str]:
        """현재 GPU 메모리에 캐시된 profile 목록."""
        return sorted(self.policy_cache.keys())

    async def close(self) -> None:
        async with self.lock:
            if self.runtime is not None:
                self.ready.clear()
                await asyncio.to_thread(self.runtime.close)
                self.runtime = None
            # Phase 7: 캐시 비우기 + GPU 메모리 해제
            self.policy_cache.clear()
            try:
                import torch
                torch.cuda.empty_cache()
            except Exception:
                pass


async def _handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, state: DaemonState) -> None:
    response: dict[str, Any]
    try:
        raw = await asyncio.wait_for(reader.readline(), timeout=5.0)
        request = json.loads(raw.decode())
        action = request.get("action")

        if action == "run":
            profile = str(
                request.get("policy_name") or request.get("profile")
                or os.environ.get("POLICY_DAEMON_PROFILE", "desk_clear_left")
            )
            task_id = str(request.get("task_id") or "daemon")

            # S14P31D101-363: boot 전엔 cold start, 이후엔 캐시 hot-swap.
            # 과거 매번 get_runtime → robot disconnect+재빌드라 PRELOAD 캐시 우회 +
            # USB/카메라 busy 로 모드 전환 즉시 실패. swap_policy 가 hit/miss 모두 robot 보존.
            if state.runtime is None:
                await state.get_runtime(profile)
                response = None
            else:
                swap_result = await state.swap_policy(profile)
                if swap_result.get("status") != "loaded":
                    response = {"status": "error", "msg": f"swap failed: {swap_result}"}
                else:
                    response = None

            if response is None:
                async with state._run_lock:
                    response = await asyncio.to_thread(state.runtime.run, task_id)

        elif action == "load_policy":
            # v4.2 hot-swap: robot 그대로, policy + bridge + processor 만 교체
            profile = str(request.get("profile") or request.get("policy_name") or "")
            if not profile:
                response = {"status": "error", "msg": "profile required"}
            else:
                response = await state.swap_policy(profile)

        elif action == "status":
            if state.runtime is None:
                response = {
                    "status": "ok", "profile": None, "arm_side": None,
                    "ready": False, "cached_profiles": [],
                }
            else:
                response = {
                    "status":          "ok",
                    "profile":         state.runtime.profile,
                    "arm_side":        state.runtime.env.get("ARM_SIDE"),
                    "ready":           state.ready.is_set(),
                    "cached_profiles": state.cached_profiles(),
                }

        elif action == "preload":
            # Phase 7: 추가 profile 들을 GPU 캐시에 미리 로드 (시연 직전 warm-up 용)
            profiles_raw = request.get("profiles") or []
            if isinstance(profiles_raw, str):
                profiles_raw = [p.strip() for p in profiles_raw.split(",") if p.strip()]
            response = {"status": "ok", "results": await state.preload(list(profiles_raw))}

        else:
            response = {"status": "error", "msg": f"unsupported action: {action!r}"}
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

            # v4.2 Phase 6: bi_so_follower flat merge 의 wrist 키 충돌 회피.
            for cam_name, cam_obj in list(_iterate_robot_cameras(runtime.robot)):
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


# SO-ARM101 그리퍼 모터 범위 (pincopen_lookup_table.json calibration 기준)
# FE RobotTwin 은 gripper 를 0~1 비율로 기대 → motorAngleDeg = gripper * 130 → LUT 조회.
# sync_read("Present_Position") 는 use_degrees=true 로 degree(0~130) 반환.
# 정규화 없이 raw degree 그대로 보내면: 예) gripper=65 → 65*130=8450 → clamp→130 → 완전 열림.
_GRIPPER_MAX_DEG: float = 130.0


def _build_joint_entry(positions: dict[str, float], prefix: str) -> dict:
    """양팔 통합 positions dict → FE 의 한쪽 팔 entry 형식 변환.

    positions 키는 {prefix}{motor_name} 형식 (예: 'left_shoulder_pan').
    motor 값이 없으면 0.0 fallback (해당 팔 카메라/모터 비활성 케이스).
    gripper 는 degree → 0~1 비율로 정규화 (FE LUT 조회 포맷).
    """
    raw_gripper = positions.get(f"{prefix}gripper", 0.0)
    gripper_ratio = max(0.0, min(1.0, raw_gripper / _GRIPPER_MAX_DEG))
    return {
        "angles": [
            positions.get(f"{prefix}shoulder_pan", 0.0),
            positions.get(f"{prefix}shoulder_lift", 0.0),
            positions.get(f"{prefix}elbow_flex", 0.0),
            positions.get(f"{prefix}wrist_flex", 0.0),
            positions.get(f"{prefix}wrist_roll", 0.0),
            0.0,
        ],
        "gripper": gripper_ratio,
    }


async def _joint_stream_loop(state: DaemonState, interval: float = 0.05) -> None:
    """데몬 idle/run 중 양팔 관절 각도를 로컬 WS 9000으로 20Hz 전송 (FE 릴레이).

    v4.2 Phase 6: telemetry_adapter.read_joint_positions 사용 (카메라 read 부담 0).
    daemon 이 항상 bi_so_follower 빌드 → 양팔 동시 송출 (반대편 0.0 패딩 제거).
    """
    import websockets
    from datetime import datetime, timezone
    from telemetry_adapter import read_joint_positions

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
                        break  # 연결 끊김 시 재접속

                    try:
                        # v4.2 Q5 fix: telemetry_adapter 사용 (lerobot 내부 API 격리)
                        positions = await asyncio.to_thread(read_joint_positions, runtime.robot)

                        if not positions:
                            # 양팔 모두 읽기 실패 시 skip
                            await asyncio.sleep(interval)
                            continue

                        # bi_so_follower 결과는 left_*/right_* prefix 키.
                        # SOFollower fallback 은 unprefixed → SELECTED_SIDE 로 라우팅.
                        if any(k.startswith(("left_", "right_")) for k in positions):
                            joint_data = {
                                "left":  _build_joint_entry(positions, prefix="left_"),
                                "right": _build_joint_entry(positions, prefix="right_"),
                            }
                        else:
                            # 단팔 fallback
                            arm_side = runtime.env.get("SELECTED_SIDE", "left")
                            joint_data = {
                                "left":  {"angles": [0.0] * 6, "gripper": 0.0},
                                "right": {"angles": [0.0] * 6, "gripper": 0.0},
                            }
                            joint_data[arm_side] = _build_joint_entry(positions, prefix="")

                        payload = {
                            "type": "joint_state",
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                            "data": joint_data,
                        }

                        await ws.send(json.dumps(payload, ensure_ascii=False))
                    except Exception as e:
                        logger.warning(f"Telemetry loop iteration failed: {e}")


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

    # Phase 7: 멀티 정책 GPU 캐시 — 시연용 정책 N 개를 boot 시점에 warm-up.
    # POLICY_PROFILES_PRELOAD="profile_a,profile_b,profile_c" 형식.
    # 명시 안 됐어도 default profile 은 snapshot 으로 캐시 등록 (이후 swap 시 cache hit).
    preload_env = os.environ.get("POLICY_PROFILES_PRELOAD", "").strip()
    preload_profiles = [p.strip() for p in preload_env.split(",") if p.strip()] if preload_env else []
    if preload_profiles:
        logger.info("Phase 7 preload 시작: %d 개 — %s", len(preload_profiles), preload_profiles)
    preload_results = await state.preload(preload_profiles)
    for prof, status in preload_results.items():
        logger.info("  preload[%s]: %s", prof, status)
    logger.info("Cached profiles: %s", state.cached_profiles())
    # S14P31D101-363: preload 완료 후 총 VRAM — 캐시 사이징 검증용
    try:
        import torch
        if torch.cuda.is_available():
            torch.cuda.synchronize()
            total_mb = torch.cuda.memory_allocated() / 1024**2
            reserved_mb = torch.cuda.memory_reserved() / 1024**2
            logger.info(
                "VRAM total after preload: allocated %.0f MB, reserved %.0f MB (%d profiles)",
                total_mb, reserved_mb, len(state.cached_profiles()),
            )
    except Exception:
        pass

    # FE 송출 담당은 외부 sender (top_yolo_runner / wrist_to_server / vision_to_server) 전담 — 기본 off.
    # 외부 sender 와 동일 camera_id 로 동시 업로드 시 ColorMode 차이로 R/B 깜빡임 발생 (S14P31D101-362).
    # 외부 sender 가 없는 환경에서만 POLICY_DAEMON_IDLE_STREAM=1 로 명시 활성.
    stream_task = None
    if _env_flag("POLICY_DAEMON_IDLE_STREAM", False):
        be_url = os.environ.get("IDLE_STREAM_BE_URL", "")
        if not be_url:
            host = os.environ.get("BACKEND_HOST", "127.0.0.1")
            be_url = f"http://{host}:8000"
        from vision.be_uploader import start_upload_worker
        upload_q = start_upload_worker(be_url)
        stream_task = asyncio.create_task(_idle_stream_loop(state, upload_q))
        logger.info("Idle streaming → %s", be_url)
    joint_stream_task = asyncio.create_task(_joint_stream_loop(state))

    if SOCKET_PATH.exists():
        SOCKET_PATH.unlink()
    server = await asyncio.start_unix_server(lambda r, w: _handle_client(r, w, state), path=str(SOCKET_PATH))
    logger.info("Policy daemon listening on %s", SOCKET_PATH)
    try:
        async with server:
            await server.serve_forever()
    finally:
        if stream_task is not None:
            stream_task.cancel()
        joint_stream_task.cancel()
        if stream_task is not None:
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
