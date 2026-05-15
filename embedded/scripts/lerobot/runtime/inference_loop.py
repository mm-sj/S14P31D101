"""record_loop 우회 + bridge 통합 inference 루프.

lerobot.scripts.lerobot_record.record_loop (line 280-429) 의 policy 경로를
재현하면서 bridge.process_observation / process_action 을 끼워넣음.

v4.2 fix:
- 에피소드 시작 시 policy.reset() + preprocessor.reset() + postprocessor.reset()
  명시 호출 (record_loop 의 331-335 패턴 유지)
- predict_action 사용 (ACT fastpath patch 자동 적용, record_with_safety.py:106-162)
- build_dataset_frame(features, frame, prefix=OBS_STR/ACTION) 정식 사용
- dataset.add_frame(frame_with_task_inside) — task 는 frame 안에 포함

bridge 삽입 위치:
1. observation 수집 → robot_observation_processor → bridge.process_observation
   → build_dataset_frame(OBS_STR) → preprocessor → policy.select_action
2. policy 출력 → postprocessor → make_robot_action → robot_action_processor
   → bridge.process_action(+ last_robot_state hold) → robot.send_action
3. dataset frame: bridge 이후 단팔 schema 기준 (Phase 3 _build_dataset_features 와 정합)
"""
from __future__ import annotations
import logging
import time
from typing import Callable

import torch

from bridge import Bridge

logger = logging.getLogger("inference_loop")


def run_inference(
    *,
    robot,
    policy,
    bridge: Bridge,
    preprocessor,
    postprocessor,
    robot_observation_processor,
    robot_action_processor,
    dataset,
    fps: int,
    control_time_s: float,
    single_task: str,
    estop_check: Callable[[], bool],
) -> dict:
    """30Hz inference 루프. record_loop 핵심 책무 + bridge 통합."""
    from lerobot.scripts.lerobot_record import predict_action, make_robot_action, build_dataset_frame
    from lerobot.utils.constants import OBS_STR, ACTION
    from lerobot.utils.utils import get_safe_torch_device
    from lerobot.utils.robot_utils import precise_sleep

    # === 에피소드 시작 reset (v4.2 Codex Q1 fix, record_loop:331-335 패턴) ===
    policy.reset()
    preprocessor.reset()
    postprocessor.reset()

    device = get_safe_torch_device(policy.config.device)
    use_amp = policy.config.use_amp
    robot_type = robot.robot_type

    timestamp = 0.0
    start_episode_t = time.perf_counter()
    last_robot_state: dict[str, float] = {}

    while timestamp < control_time_s:
        start_loop_t = time.perf_counter()

        if estop_check():
            return {"status": "estop"}

        # 1. observation 수집 (bi_so_follower → left_/right_ prefix 키)
        # retry: lerobot 의 sync_read 1회 실패 (SerialException / ConnectionError) 시
        # 모터 통신 glitch 흡수. 5회 모두 실패 시에만 raise.
        for _retry in range(5):
            try:
                obs = robot.get_observation()
                break
            except Exception as exc:
                if _retry == 4:
                    raise
                logger.warning("get_observation retry %d/5: %s", _retry + 1, exc)
                time.sleep(0.05)

        # 2. observation processor (이미지 색공간 변환 등, default Identity)
        obs_processed = robot_observation_processor(obs)

        # 2.5. last_robot_state 갱신 (모터 키만, 다음 tick 의 hold 용)
        #      이미지 키 제외 — bridge.process_action 이 hold 에 쓰는 건 모터값 뿐.
        last_robot_state = {
            k: v for k, v in obs_processed.items()
            if not (isinstance(v, (bytes, bytearray)) or hasattr(v, "shape"))
        }

        # 3. bridge: bimanual raw → 단팔 정책 키 (ARM_SIDE=both 면 passthrough)
        obs_for_policy = bridge.process_observation(obs_processed)

        # 4. build_dataset_frame(OBS_STR) — dataset.features 스키마 기반 정식 빌더
        observation_frame = build_dataset_frame(dataset.features, obs_for_policy, prefix=OBS_STR)

        # 5~6. predict_action: preprocessor + policy.select_action + postprocessor 통합 호출.
        #     ACT fastpath patch (record_with_safety.py:118-162) 가 여기서 자동 동작.
        action_values = predict_action(
            observation=observation_frame,
            policy=policy,
            device=device,
            preprocessor=preprocessor,
            postprocessor=postprocessor,
            use_amp=use_amp,
            task=single_task,
            robot_type=robot_type,
        )

        # 7. make_robot_action: action_values (단팔 schema) → RobotAction dict
        act_processed_policy = make_robot_action(action_values, dataset.features)

        # 8. robot_action_processor: default Identity ((action, obs) 튜플)
        robot_action_to_send = robot_action_processor((act_processed_policy, obs))

        # 9. bridge: 단팔 정책 action → bimanual robot 명령 (+ 반대편 hold)
        action_for_robot = bridge.process_action(robot_action_to_send, last_robot_state)

        # 10. robot.send_action — bi_so_follower 가 left_/right_ prefix 검사 후 자식 arm 으로 forward
        # retry: send_action 내부 sync_read("Present_Position") 의 일시적 glitch 흡수.
        # (gripper_safety.py:134 → so_follower.py:216 → sync_read → ConnectionError 경로)
        for _retry in range(5):
            try:
                sent = robot.send_action(action_for_robot)
                break
            except Exception as exc:
                if _retry == 4:
                    raise
                logger.warning("send_action retry %d/5: %s", _retry + 1, exc)
                time.sleep(0.05)

        # 11. dataset frame — bridge 이후 단팔 schema 기준 (dataset.features 와 정합)
        if dataset is not None:
            try:
                action_frame = build_dataset_frame(dataset.features, action_values, prefix=ACTION)
                frame = {**observation_frame, **action_frame, "task": single_task}
                dataset.add_frame(frame)
            except (IndexError, KeyError, TypeError) as exc:
                logger.warning("dataset.add_frame skip (shape mismatch): %s", exc)

        # 12. timing 유지 (30Hz)
        dt_s = time.perf_counter() - start_loop_t
        sleep_time_s = 1.0 / fps - dt_s
        if sleep_time_s < 0:
            logger.warning(
                f"Inference loop slower ({1 / dt_s:.1f} Hz) than target FPS ({fps} Hz)."
            )
        precise_sleep(max(sleep_time_s, 0.0))

        timestamp = time.perf_counter() - start_episode_t

    return {"status": "done"}
