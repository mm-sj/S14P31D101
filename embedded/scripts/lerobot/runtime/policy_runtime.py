from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import replace
from types import MethodType

from daemon_config import (
    EstopError,
    RestPoseError,
    ROOT_DIR,
    _auto_derive_roi_env_from_model,
    _config_args,
    _estop_seen,
    _load_runtime_env,
    _make_dataset_repo_id,
    _parse_record_config,
    _validate_roi_env_guard,
    validate_arm_side,
)

logger = logging.getLogger("policy_daemon")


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

    def run(self, task_id: str = "daemon", on_observation=None, skip_initial_rest_check: bool = False) -> dict[str, str]:
        if _estop_seen():
            return {"status": "estop"}

        # Dynamic per-task environment variables update (support swap_policy)
        os.environ.update(self.env)

        from lerobot.datasets.video_utils import VideoEncodingManager
        from inference_loop import run_inference

        self._arm_estop_guard()
        # 정책 시작 직전 active arm 이 rest pose 인지 검증 (read-only).
        # phase1_auto처럼 의도적으로 비-rest 자세에서 시작하는 경우 skip_initial_rest_check=True.
        if not skip_initial_rest_check:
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
            return {"status": "estop"}
        except Exception as exc:  # noqa: BLE001
            # 실패 시 로봇 상태 미지 — 자동 rest 이동 안 함 (운영자 수동 개입 필요)
            logger.exception("Policy run failed")
            return {"status": "error", "msg": f"{type(exc).__name__}: {exc}"}
        finally:
            dataset.finalize()
