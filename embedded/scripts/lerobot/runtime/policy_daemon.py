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
import re
import subprocess
import sys
import time

os.environ["LEROBOT_AUTO_STOP_ENABLE"] = "true"
from dataclasses import replace
from pathlib import Path
from types import MethodType
from typing import Any

SOCKET_PATH = Path(os.environ.get("POLICY_DAEMON_SOCKET", "/tmp/policy_daemon.sock"))
ESTOP_FILE = Path("/tmp/.estop")
ROOT_DIR = Path(__file__).resolve().parents[3]  # embedded/
LEGACY_ESTOP_FILE = ROOT_DIR.parent / ".estop"
# 사용자 트리거(웹 버튼 / LCD 터치) 전용. watchdog 의 swap pressure 오발 차단을 위해
# server.py 의 e_stop 커맨드 핸들러만 이 파일을 생성/삭제하고 daemon 은 이 파일만 검사.
USER_ESTOP_FILE = Path("/tmp/.estop_user")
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


class RestPoseError(RuntimeError):
    """Active arm rest 정렬 실패 — inference 진입을 거부해야 함.

    ARM_SIDE 가 가리키는 활성 팔의 rest 이동에서 JSON 부재/통신 실패/
    스키마 mismatch 가 발생하면 raise. 운영자 책임 영역 (환경 세팅) 의
    실패이므로 silent skip 대신 fail-fast 로 status='error' 를 반환해야 함.
    """


def _env_flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "n", "off", ""}


def _estop_seen() -> bool:
    # 사용자가 명시적으로 누른 e-stop 만 인식 (웹 버튼 / LCD 터치 → server.py 커맨드 핸들러).
    # watchdog 자동 생성 ESTOP_FILE / LEGACY_ESTOP_FILE 은 swap pressure / 모드 전환 freeze
    # 등으로 의도치 않게 발동되는 사례가 빈번해 daemon 단에서 무시.
    return USER_ESTOP_FILE.exists()


def _resolve_profile(profile: str) -> Path:
    candidates = [
        ROOT_DIR / "config" / "lerobot" / "production" / f"eval_{profile}.env",
    ]
    for path in candidates:
        if path.is_file():
            return path
    raise FileNotFoundError(f"eval profile not found: {profile} (production 폴더 내에 존재해야 합니다.)")


def _load_runtime_env(profile: str) -> dict[str, str]:
    eval_env = _resolve_profile(profile)
    robot_env = ROOT_DIR / "config" / "lerobot" / "robot.env"
    host_env = ROOT_DIR / "config" / "lerobot" / "host.local.env"
    common_env = ROOT_DIR / "scripts" / "lerobot" / "lib" / "common_env.sh"

    script = r"""
set -euo pipefail
cd "$ROOT_DIR"
export HF_LEROBOT_CALIBRATION="${HF_LEROBOT_CALIBRATION:-$ROOT_DIR/calibration/lerobot/shared}"
# Reset ROI env so prior profile's auto-derived values don't leak (bug/camera/005).
# kboard (roi-center) 박힌 후 wm_remove preload 시 subprocess 가 그 값 상속 → auto_derive
# "cam_already" 판단 → no-op → halfR vs roi-center mismatch raise.
# host.local.env / eval_*.env 의 명시는 아래 source 가 다시 박으므로 leak 차단 전용.
unset LEROBOT_ROI_ENABLE LEROBOT_CAM_MODE LEROBOT_ROI_FRONT_KEYS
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


_ROI_FALSE_VALUES = {"", "0", "false", "no", "n", "off"}


def _auto_derive_roi_env_from_model(env: dict[str, str], profile: str) -> None:
    """POLICY_REPO_ID 모델 이름 토큰 보고 LEROBOT_ROI_ENABLE/LEROBOT_CAM_MODE 자동 setdefault.

    팀원 production/eval_*.env 가 halfL/halfR 모델만 가리키고 ROI env 안 박은 케이스 대응.
    평소대로 run 명령 돌리면 daemon 이 모델 이름 토큰 보고 알맞은 ROI 모드로 자동 활성.

    env 에 이미 명시되어있으면 건드리지 않음 (사용자/팀원 명시 우선 — 검증은 _validate 가).
    토큰 없으면 (masked_act / 일반 act) 안 건드림 (raw frame 유지).
    ambiguous (halfL+halfR 동시) / unknown half* 는 _validate 가 raise.
    """
    policy_repo_id = env.get("POLICY_REPO_ID", "").strip()
    if not policy_repo_id:
        return

    policy_name = policy_repo_id.rsplit("/", 1)[-1].lower()
    has_half_l = re.search(r"(^|_)halfl(?=_|$)", policy_name) is not None
    has_half_r = re.search(r"(^|_)halfr(?=_|$)", policy_name) is not None
    has_roi = re.search(r"(^|_)roi(?=_|$)", policy_name) is not None

    derived_mode: str | None = None
    if has_half_l and not has_half_r:
        derived_mode = "roi-half-left"
    elif has_half_r and not has_half_l:
        derived_mode = "roi-half-right"
    elif has_roi:
        derived_mode = "roi-center"

    if derived_mode is None:
        return

    roi_already = "LEROBOT_ROI_ENABLE" in env and env["LEROBOT_ROI_ENABLE"].strip() != ""
    cam_already = "LEROBOT_CAM_MODE" in env and env["LEROBOT_CAM_MODE"].strip() != ""

    derived: list[str] = []
    if not roi_already:
        env["LEROBOT_ROI_ENABLE"] = "true"
        derived.append("LEROBOT_ROI_ENABLE=true")
    if not cam_already:
        env["LEROBOT_CAM_MODE"] = derived_mode
        derived.append(f"LEROBOT_CAM_MODE={derived_mode}")

    if derived:
        print(
            f"[roi_auto] profile={profile!r} model={policy_repo_id!r}: "
            f"auto-derived {', '.join(derived)} from model name token",
            flush=True,
        )


def _validate_roi_env_guard(env: dict[str, str], profile: str) -> None:
    """POLICY_REPO_ID 모델 이름 토큰 ↔ LEROBOT_ROI_ENABLE / LEROBOT_CAM_MODE 정합성 검증.

    halfL/halfR/roi 토큰 ↔ roi-half-left/roi-half-right/roi-center + ROI_ENABLE=true 강제.
    토큰 없는 모델 (예: masked_act / 비-ROI) 은 ROI_ENABLE unset/false 만 허용.
    cross-wire (halfL 모델 + roi-half-right env) 는 좌우 뒤집힘 사고 직결 → RuntimeError.
    """
    policy_repo_id = env.get("POLICY_REPO_ID", "").strip()
    if not policy_repo_id:
        raise RuntimeError(f"[roi_guard] missing POLICY_REPO_ID for profile={profile!r}")

    policy_name = policy_repo_id.rsplit("/", 1)[-1].lower()
    has_half_l = re.search(r"(^|_)halfl(?=_|$)", policy_name) is not None
    has_half_r = re.search(r"(^|_)halfr(?=_|$)", policy_name) is not None
    has_roi = re.search(r"(^|_)roi(?=_|$)", policy_name) is not None
    has_unknown_half = re.search(r"(^|_)half[a-z0-9]*(?=_|$)", policy_name) is not None

    if has_half_l and has_half_r:
        raise RuntimeError(
            f"[roi_guard] ambiguous ROI model tokens: profile={profile!r} "
            f"model={policy_repo_id!r} contains both halfL and halfR"
        )

    expected_mode: str | None = None
    expected_enabled = False
    expected_label = "non-ROI model"
    if has_half_l:
        expected_mode = "roi-half-left"
        expected_enabled = True
        expected_label = "user-left ROI model"
    elif has_half_r:
        expected_mode = "roi-half-right"
        expected_enabled = True
        expected_label = "user-right ROI model"
    elif has_roi:
        expected_mode = "roi-center"
        expected_enabled = True
        expected_label = "center ROI model"
    elif has_unknown_half:
        raise RuntimeError(
            f"[roi_guard] unsupported ROI model token: profile={profile!r} "
            f"model={policy_repo_id!r}; expected token halfL, halfR, or roi"
        )

    roi_raw = env.get("LEROBOT_ROI_ENABLE")
    roi_text = "" if roi_raw is None else roi_raw.strip().lower()
    cam_raw = env.get("LEROBOT_CAM_MODE")
    cam_mode = "" if cam_raw is None else cam_raw.strip().lower()
    roi_enabled = roi_text == "true"
    roi_disabled = roi_raw is None or roi_text in _ROI_FALSE_VALUES

    if expected_enabled:
        if not roi_enabled or cam_mode != expected_mode:
            raise RuntimeError(
                f"[roi_guard] ROI/model env mismatch: profile={profile!r} "
                f"model={policy_repo_id!r}; got LEROBOT_ROI_ENABLE={roi_raw!r}, "
                f"LEROBOT_CAM_MODE={cam_raw!r}; expected LEROBOT_ROI_ENABLE='true', "
                f"LEROBOT_CAM_MODE='{expected_mode}' ({expected_label})"
            )
    elif not roi_disabled:
        raise RuntimeError(
            f"[roi_guard] ROI/model env mismatch: profile={profile!r} "
            f"model={policy_repo_id!r}; got LEROBOT_ROI_ENABLE={roi_raw!r}, "
            f"LEROBOT_CAM_MODE={cam_raw!r}; expected LEROBOT_ROI_ENABLE unset/false "
            f"for {expected_label} (LEROBOT_CAM_MODE ignored)"
        )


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
    # S14P31D101-363: FeetechMotorsBus 포트 스레드 안정성 패치 (Port is in use! 방지)
    # SOFollower(SO-ARM101)는 FeetechMotorsBus 사용 — DynamixelMotorsBus 아님.
    # __init__ wrap으로 인스턴스 생성 시점에 _bus_lock 사전 부여 → lazy init race 원천 차단.
    try:
        import threading
        from lerobot.motors.feetech.feetech import FeetechMotorsBus

        _orig_feetech_init = FeetechMotorsBus.__init__

        def _patched_feetech_init(self, *args, **kwargs):
            _orig_feetech_init(self, *args, **kwargs)
            self._bus_lock = threading.RLock()

        FeetechMotorsBus.__init__ = _patched_feetech_init

        def make_locked_method(orig_method):
            def locked_method(self, *args, **kwargs):
                lock = getattr(self, "_bus_lock", None)
                if lock is None:  # 혹시 __init__ 전 호출 시 fallback
                    lock = threading.RLock()
                    self._bus_lock = lock
                with lock:
                    return orig_method(self, *args, **kwargs)
            return locked_method

        for method_name in ["read", "write", "sync_read", "sync_write", "ping", "broadcast_ping", "_read", "_write", "_sync_read", "_sync_write"]:
            if hasattr(FeetechMotorsBus, method_name):
                orig = getattr(FeetechMotorsBus, method_name)
                setattr(FeetechMotorsBus, method_name, make_locked_method(orig))

        logger.info("Successfully patched FeetechMotorsBus with thread-safe per-bus instance lock")
    except Exception as e:
        logger.error(f"Failed to patch FeetechMotorsBus for thread-safety: {e}")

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
    try:
        from apply_roi_patch import apply_roi_patch
    except ImportError:
        apply_roi_patch = None

    apply_calibration_auto_accept_patch()
    apply_keep_torque_on_disconnect_patch()
    apply_goal_sync_on_enable_torque_patch()
    apply_gripper_safety_patch()
    apply_act_queue_fastpath_patch()
    apply_record_timing_patch()
    # camera_daemon SHM 어댑터로 카메라 클래스 swap — frame_upload 패치보다 먼저.
    apply_camera_daemon_patch()
    apply_frame_upload_patch()
    if apply_roi_patch is not None:
        apply_roi_patch()


class PolicyRuntime:
    def __init__(self, profile: str) -> None:
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        self.profile = profile
        self.env = _load_runtime_env(profile)
        _auto_derive_roi_env_from_model(self.env, profile)
        _validate_roi_env_guard(self.env, profile)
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

    def _load_pose_target(self, kind: str) -> dict[str, dict[str, float]] | None:
        """ARM_SIDE 별 follower pose JSON 로드 (kind=rest|done).

        - kind="rest": follower_{side}_rest_pose.json (idle/시연 시작 자세)
        - kind="done": follower_{side}_done_pose.json (ACT task 종료 자세)

        반환 형식: {"left": {motor: pos}, "right": {motor: pos}} — ARM_SIDE 가
        가리키는 활성 팔만 포함. ARM_SIDE=both 면 양쪽 모두.

        모든 active side 의 JSON 이 없거나 모두 로드 실패면 None.
        """
        arm_side = self.env.get("ARM_SIDE", "right")
        if arm_side == "both":
            sides = ["left", "right"]
        elif arm_side in ("left", "right"):
            sides = [arm_side]
        else:
            logger.warning("unknown ARM_SIDE=%s — %s pose skip", arm_side, kind)
            return None

        targets: dict[str, dict[str, float]] = {}
        for side in sides:
            pose_path = ROOT_DIR / "config" / "lerobot" / f"follower_{side}_{kind}_pose.json"
            if not pose_path.is_file():
                logger.warning("Follower %s pose JSON 없음 — %s skip: %s", kind, side, pose_path)
                continue
            try:
                data = json.loads(pose_path.read_text())
                targets[side] = {k.removesuffix(".pos"): float(v) for k, v in data["pose"].items()}
            except Exception as exc:  # noqa: BLE001
                logger.warning("Follower %s pose 로드 실패 — %s skip: %s", kind, side, exc)
        return targets if targets else None

    def _load_follower_rest_target(self) -> dict[str, dict[str, float]] | None:
        """idle 자세 (rest pose) 로드 — _check_at_follower_rest / _goto_follower_rest 용."""
        return self._load_pose_target("rest")

    def _load_follower_done_target(self) -> dict[str, dict[str, float]] | None:
        """ACT task 종료 자세 (done pose) 로드 — inference 의 도달 검사용."""
        return self._load_pose_target("done")

    def _check_at_follower_rest(self, tolerance_deg: float | None = None) -> None:
        """Inference 시작 직전에 active arm 이 rest pose 자세인지 read-only 검증.

        디자인 의도:
          - task 시작 책임은 "이전 task 의 post-run rest 이동" 이 진다.
          - 첫 task 진입 직전엔 운영자가 follower_rest.py 로 정렬 (j2.sh 정지 상태).
          - 여기는 read 만 → 자세 mismatch 면 RestPoseError raise → run() 이 status='error' 반환.
          - 매 cycle pre-run 이동을 안 하므로 task 간 transition 시간 단축.

        tolerance_deg: 모터별 |target-present| 허용 한계. None 이면
        REST_POSE_CHECK_TOLERANCE_DEG 환경변수 (default 10.0) 사용.
        """
        if _estop_seen():
            logger.info("E-STOP 감지 — rest pose 체크 skip")
            return

        if tolerance_deg is None:
            tolerance_deg = float(os.environ.get("REST_POSE_CHECK_TOLERANCE_DEG", "10.0"))

        targets = self._load_follower_rest_target()
        if not targets:
            raise RestPoseError("rest pose target 로드 실패 — JSON 부재 또는 ARM_SIDE 오설정")

        if hasattr(self.robot, "left_arm") and hasattr(self.robot, "right_arm"):
            arm_buses = {
                "left":  getattr(self.robot.left_arm,  "bus", None),
                "right": getattr(self.robot.right_arm, "bus", None),
            }
        else:
            side = self.env.get("ARM_SIDE", "right")
            arm_buses = {side: getattr(self.robot, "bus", None)}

        for side, target in targets.items():
            bus = arm_buses.get(side)
            if bus is None:
                raise RestPoseError(f"rest pose 체크: {side} arm bus 없음 ({type(self.robot).__name__})")

            try:
                current = bus.sync_read("Present_Position")
            except Exception as exc:
                raise RestPoseError(f"Present_Position 읽기 실패({side}): {exc}") from exc

            common = [k for k in target if k in current]
            if not common:
                raise RestPoseError(
                    f"rest target/present 공통 모터 없음({side}) — "
                    f"target={list(target.keys())} present={list(current.keys())}"
                )

            offenders = []
            for k in common:
                delta = abs(float(current[k]) - target[k])
                if delta > tolerance_deg:
                    offenders.append(f"{k}={delta:.1f}°")
            if offenders:
                raise RestPoseError(
                    f"rest pose 미정렬({side}, tol={tolerance_deg}°): "
                    f"{', '.join(offenders)} — 이전 task 의 post-run rest 이동 실패 또는 "
                    f"운영자가 follower_rest.py 로 정렬 필요"
                )

            logger.info("Follower(%s) rest pose 체크 OK (motors=%d, max_delta<=%.1f°)",
                        side, len(common), tolerance_deg)

    def _goto_follower_rest(
        self,
        duration_s: float = 3.0,
        on_observation=None,
    ) -> None:
        """Active arm 을 rest pose 로 smoothstep 보간 이동.

        BiSOFollower 환경에서 self.robot.bus 가 없으므로 left_arm.bus /
        right_arm.bus 를 side 별로 사용. _load_follower_rest_target 이 ARM_SIDE
        에 따라 active sides 만 반환하므로 여기서 도는 모든 side 는 활성 팔.

        실패 처리: active 팔의 read/write/스키마 실패는 RestPoseError 로 raise
        (호출자 run() 이 status='error' 반환하도록). E-STOP 은 silent return.
        snap-back 정렬 단계는 best-effort (이미 본 이동 완료 → 실패해도 안전).
        """
        if _estop_seen():
            logger.info("E-STOP 감지 — rest pose 이동 skip")
            return

        targets = self._load_follower_rest_target()
        if not targets:
            raise RestPoseError("rest pose target 로드 실패 — JSON 부재 또는 ARM_SIDE 오설정")

        # BiSOFollower → side 별 bus, 단팔 SOFollower fallback
        is_biarm = hasattr(self.robot, "left_arm") and hasattr(self.robot, "right_arm")
        if is_biarm:
            arm_buses = {
                "left":  getattr(self.robot.left_arm,  "bus", None),
                "right": getattr(self.robot.right_arm, "bus", None),
            }
        else:
            side = self.env.get("ARM_SIDE", "right")
            arm_buses = {side: getattr(self.robot, "bus", None)}

        for side, target in targets.items():
            bus = arm_buses.get(side)
            if bus is None:
                raise RestPoseError(f"rest pose: {side} arm bus 없음 ({type(self.robot).__name__})")

            try:
                current = bus.sync_read("Present_Position")
            except Exception as exc:
                raise RestPoseError(f"Present_Position 읽기 실패({side}): {exc}") from exc

            common = [k for k in target if k in current]
            if not common:
                raise RestPoseError(
                    f"rest target/present 공통 모터 없음({side}) — "
                    f"target={list(target.keys())} present={list(current.keys())}"
                )

            steps = max(30, int(duration_s * 30))  # 30 Hz
            logger.info("Follower(%s) rest pose 이동 (duration=%.1fs, motors=%d)",
                        side, duration_s, len(common))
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
                    bus.sync_write("Goal_Position", goal)
                except Exception as exc:
                    raise RestPoseError(f"rest sync_write 실패({side}): {exc}") from exc

                # 텔레메트리(_joint_stream_loop) 가 is_inferring=True 동안 latest_obs
                # 를 재사용하므로, rest 이동 중에도 보간된 goal 위치를 push 해 디지털
                # 트윈 frozen 방지. side prefix + .pos suffix 는 _build_joint_entry
                # 가 기대하는 키 포맷.
                if on_observation is not None:
                    side_prefix = f"{side}_" if is_biarm else ""
                    on_observation({
                        f"{side_prefix}{k}.pos": float(v) for k, v in goal.items()
                    })

                time.sleep(duration_s / steps)

            # 이동 완료 후 Goal=Present 로 정렬 — snap-back 방지 (best-effort)
            # (docs/bug/lerobot/001_aux_camera_arm_snap_back.md 참고)
            if _estop_seen():
                logger.warning("rest 완료 직후 E-STOP 감지 — finalize skip")
                return
            try:
                present = bus.sync_read("Present_Position")
                bus.sync_write("Goal_Position", present)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Goal=Present 동기화 실패(%s) — 무시: %s", side, exc)

        logger.info("Follower rest pose 이동 완료 (sides=%s)", list(targets.keys()))

    def run(self, task_id: str = "daemon", on_observation=None) -> dict[str, str]:
        if _estop_seen():
            return {"status": "estop"}

        # Dynamic per-task environment variables update (support swap_policy)
        os.environ.update(self.env)

        from lerobot.datasets.video_utils import VideoEncodingManager
        from inference_loop import run_inference

        self._arm_estop_guard()
        # 정책 시작 직전 active arm 이 rest pose 인지 검증 (read-only).
        # task 시작 자세 보장은 "이전 task 의 post-run rest 이동" 이 책임.
        # 첫 task 진입 직전엔 운영자가 follower_rest.py 로 정렬 (j2.sh 정지 상태).
        # mismatch 면 RestPoseError → status='error' 반환 → ACT 가 임의 자세에서
        # 시작해 큰 delta 누적으로 폭주하는 사고 (S14P31D101-363) 차단.
        try:
            self._check_at_follower_rest()
        except RestPoseError as exc:
            logger.warning("Pre-run rest pose 미정렬 감지 → rest pose 로 자동 정렬 시도 (이유: %s)", exc)
            try:
                self._goto_follower_rest(duration_s=4.0)
                self._check_at_follower_rest()
                logger.info("자동 rest pose 정렬 및 검증 성공")
            except Exception as auto_exc:
                logger.error("자동 rest pose 정렬 실패 — inference 진입 거부: %s", auto_exc)
                return {"status": "error", "msg": f"rest_pose_failed: {auto_exc}"}

        # ACT task 종료 자세 (done pose) 로드 — inference_loop 에 전달.
        # idle (rest) 자세와 다른 별도 JSON. capture: follower_rest.py --kind done
        # 모든 시연 task 의 종료 자세가 동일하다는 운영 가정 (S14P31D101-363).
        done_target_for_inference = self._load_follower_done_target()
        if done_target_for_inference is None:
            logger.warning(
                "done pose JSON 미설정 — rest 도달 기반 종료 비활성. auto-stop 만으로 종료. "
                "follower_rest.py --side {right|left} --capture --kind done 으로 캡처 필요."
            )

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
                    on_observation=on_observation,
                    rest_target=done_target_for_inference,
                )
                if result["status"] == "estop":
                    return result
                # add_frame 이 매번 shape mismatch 로 skip 되는 경우 buffer 가 비어
                # save_episode 가 ValueError 로 raise 됨. 그러나 inference 자체는
                # 정상 종료 (done) 이므로 시연 흐름 보호를 위해 저장 실패는 warning 만.
                try:
                    dataset.save_episode()
                except ValueError as exc:
                    logger.warning("dataset.save_episode skip (빈 buffer): %s", exc)
            # ACT 정상 종료 → follower arm rest pose 로 복귀 (다음 task 의 시작 자세 보장).
            # 실패해도 ACT 성공 결과는 유지 — 예외는 로그만 남기고 done 반환.
            # 다음 task 의 _check_at_follower_rest 가 mismatch 를 잡아낼 것.
            try:
                self._goto_follower_rest(on_observation=on_observation)
            except RestPoseError as exc:
                logger.error("Post-run rest pose 이동 실패 — done 유지: %s", exc)
            except Exception:  # noqa: BLE001
                logger.exception("Post-run rest pose 중 예상 외 예외 — done 유지")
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
        # S14P31D101-363: inference 가 read 한 obs 를 telemetry 가 재사용
        # (시리얼 bus 동시 점유 race 차단). is_inferring 으로 분기.
        self.latest_obs: dict | None = None
        self.is_inferring: bool = False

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
        _auto_derive_roi_env_from_model(new_env, profile)
        _validate_roi_env_guard(new_env, profile)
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

                # process env 동기화 (boot 시 PolicyRuntime.__init__ 라인 594 와 같은 갱신).
                # apply_roi_patch 의 dynamic _is_enabled()/_cam_mode() 가 os.environ 참조하므로
                # swap 시 LEROBOT_ROI_ENABLE/LEROBOT_CAM_MODE 가 새 profile 값으로 반영되어야 함.
                # 이게 없으면 cache hit swap 시 ROI 모드가 갈아치워지지 않는다.
                os.environ.update(cached["env"])

                # rebind 직후 reset 4종 (cache hit 시에도 이전 inference stateful 잔재 정리)
                # bridge.reset() 누락 시 _held_positions 가 stale → 왼팔 jerk (S14P31D101-363).
                runtime.policy.reset()
                runtime.preprocessor.reset()
                runtime.postprocessor.reset()
                runtime.bridge.reset()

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
                # S14P31D101-363: inference 의 obs 를 telemetry 가 재사용하도록 콜백 + 플래그 set
                # inference 는 양팔 전체 obs, rest 이동은 단일 side dict 만 push 하므로
                # merge 로 누적해 반대 side 가 frozen 되지 않게 함.
                def _on_obs(obs: dict) -> None:
                    prev = state.latest_obs
                    state.latest_obs = {**prev, **obs} if prev else dict(obs)

                async with state._run_lock:
                    state.is_inferring = True
                    try:
                        response = await asyncio.to_thread(state.runtime.run, task_id, _on_obs)
                    finally:
                        state.is_inferring = False
                        state.latest_obs = None

        elif action == "load_policy":
            # v4.2 hot-swap: robot 그대로, policy + bridge + processor 만 교체
            profile = str(request.get("profile") or request.get("policy_name") or "")
            if not profile:
                response = {"status": "error", "msg": "profile required"}
            else:
                response = await state.swap_policy(profile)


        elif action == "goto_rest":
            if state.runtime is None:
                response = {"status": "error", "msg": "runtime not initialized"}
            else:
                duration_s = float(request.get("duration_s", 3.0))

                def _on_obs_rest(obs: dict) -> None:
                    prev = state.latest_obs
                    state.latest_obs = {**prev, **obs} if prev else dict(obs)

                async with state._run_lock:
                    state.is_inferring = True
                    try:
                        await asyncio.to_thread(
                            state.runtime._goto_follower_rest, duration_s, _on_obs_rest
                        )
                        response = {"status": "done"}
                    except Exception as exc:
                        response = {"status": "error", "msg": f"{type(exc).__name__}: {exc}"}
                    finally:
                        state.is_inferring = False
                        state.latest_obs = None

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
    from websockets.exceptions import ConnectionClosed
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

                    # heartbeat 를 read/send 시도 앞으로 이동 — ACT inference 중
                    # latest_obs=None 또는 빈 positions 로 continue 가 발생해도
                    # heartbeat 가 유지돼야 server.py watchdog(10s) 에 안 끊김.
                    now = asyncio.get_event_loop().time()
                    if now - last_hb_time >= 5.0:
                        try:
                            await ws.send(json.dumps({"type": "heartbeat"}, ensure_ascii=False))
                        except ConnectionClosed as e:
                            logger.warning(f"Joint stream closed during heartbeat, reconnecting: {e}")
                            break
                        except Exception:
                            pass
                        last_hb_time = now

                    try:
                        # S14P31D101-363: inference 중이면 inference 가 read 한 obs 재사용
                        # → 시리얼 bus 동시 점유 race 차단. idle 시간엔 직접 read.
                        # _build_joint_entry 가 기대하는 키 형식은 prefix+motor (e.g. left_shoulder_pan,
                        # `.pos` 없음). obs 의 키는 `.pos` suffix 가 붙어 있으므로 제거 후 박음.
                        if state.is_inferring:
                            if state.latest_obs is None:
                                await asyncio.sleep(interval)
                                continue
                            positions = {
                                k.removesuffix(".pos"): float(v)
                                for k, v in state.latest_obs.items()
                                if k.endswith(".pos") and not hasattr(v, "shape")
                            }
                        else:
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
                    except ConnectionClosed as e:
                        # ACT inference 중 시리얼 bus 점유로 heartbeat 5초 누락 시
                        # server.py watchdog 이 connection 을 close. inner exception 을
                        # swallow 하면 closed ws 로 무한 send → 영원히 telemetry 0건.
                        # break 로 inner while 종료 → async with 종료 → outer 재연결.
                        logger.warning(f"Joint stream closed during send, reconnecting: {e}")
                        break
                    except Exception as e:
                        logger.warning(f"Telemetry loop iteration failed (reconnecting): {e}")
                        break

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
    profile = os.environ.get("POLICY_DAEMON_PROFILE", "kboard_create_bimanual")
    try:
        await state.get_runtime(profile)
    except Exception as e:
        logger.error(f"Failed to initialize active profile {profile} at boot: {e}", exc_info=True)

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
