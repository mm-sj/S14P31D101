from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import time
from pathlib import Path

os.environ["LEROBOT_AUTO_STOP_ENABLE"] = "true"

SOCKET_PATH = Path(os.environ.get("POLICY_DAEMON_SOCKET", "/tmp/policy_daemon.sock"))
ESTOP_FILE = Path("/tmp/.estop")
USER_ESTOP_FILE = Path("/tmp/.estop_user")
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

logger = logging.getLogger("policy_daemon")


class EstopError(RuntimeError):
    """Raised when /tmp/.estop_user is observed during policy execution."""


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
    return USER_ESTOP_FILE.exists() or LEGACY_ESTOP_FILE.exists()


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

    apply_calibration_auto_accept_patch()
    apply_keep_torque_on_disconnect_patch()
    apply_goal_sync_on_enable_torque_patch()
    apply_gripper_safety_patch()
    apply_act_queue_fastpath_patch()
    apply_record_timing_patch()
    # camera_daemon SHM 어댑터로 카메라 클래스 swap — frame_upload 패치보다 먼저.
    apply_camera_daemon_patch()
    apply_frame_upload_patch()
    # ROI crop+resize — LEROBOT_ROI_ENABLE=true 일 때만 활성 (no-op otherwise).
    try:
        from apply_roi_patch import apply_roi_patch
    except ImportError:
        apply_roi_patch = None
    if apply_roi_patch is not None:
        apply_roi_patch()
