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
import os
import time
from collections import deque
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
    on_observation: Callable[[dict], None] | None = None,
    rest_target: dict[str, dict[str, float]] | None = None,
) -> dict:
    """30Hz inference 루프. record_loop 핵심 책무 + bridge 통합."""
    from lerobot.scripts.lerobot_record import predict_action, make_robot_action, build_dataset_frame
    from lerobot.utils.constants import OBS_STR, ACTION
    from lerobot.utils.utils import get_safe_torch_device
    from lerobot.utils.robot_utils import precise_sleep

    # === 에피소드 시작 reset (v4.2 Codex Q1 fix, record_loop:331-335 패턴) ===
    # bridge.reset() 은 same-profile no-op swap 분기 (policy_daemon swap_policy:929)
    # 도 커버하기 위해 여기서 한 번 더 호출 — _held_positions stale 차단 (S14P31D101-363).
    policy.reset()
    preprocessor.reset()
    postprocessor.reset()
    bridge.reset()

    # record_with_safety 패치 내부 전역 카운터/히스토리 초기화 (S14P31D101-363)
    # 리셋 안 할 경우 다음 task 실행 시 이전 카운터가 유지되어 즉시 auto-stop 에러 발생 가능.
    import record_with_safety
    record_with_safety._ACTION_LOG_COUNTER = 0
    record_with_safety._ACTION_HISTORY.clear()

    device = get_safe_torch_device(policy.config.device)
    use_amp = policy.config.use_amp
    robot_type = robot.robot_type

    # === auto-stop heuristic (S14P31D101-363) ===
    # record_with_safety.py:561-572 의 알고리즘을 daemon 경로로 포팅.
    # 최근 window 동안 active arm 의 target/present 가 모두 threshold 미만으로
    # 정지하면 task 완료로 판단해 status=done 반환. EPISODE_TIME_S=300s timeout 만
    # 의존하던 기존 운영의 시연 cycle 지연 (모드당 5분 lock) 해소.
    auto_stop_enabled = os.environ.get("LEROBOT_AUTO_STOP_ENABLE", "false").strip().lower() == "true"
    auto_stop_min_steps = int(os.environ.get("LEROBOT_AUTO_STOP_MIN_STEPS", "90"))
    auto_stop_threshold = float(os.environ.get("LEROBOT_AUTO_STOP_THRESHOLD", "1.5"))
    auto_stop_window = int(os.environ.get("LEROBOT_AUTO_STOP_WINDOW", "90"))
    target_history: deque = deque(maxlen=auto_stop_window)
    present_history: deque = deque(maxlen=auto_stop_window)
    auto_stop_step = 0
    if auto_stop_enabled:
        logger.info(
            "auto-stop on: window=%d min_steps=%d threshold=%.2f° (active arm=%s)",
            auto_stop_window, auto_stop_min_steps, auto_stop_threshold, bridge.arm_side,
        )

    # === task 종료 자세 (done pose) 도달 기반 종료 (S14P31D101-363) ===
    # rest_target = follower_{side}_done_pose.json (idle 자세와 별개, ACT 학습 끝 자세).
    # 모든 시연 task 의 종료 자세가 동일하다는 운영 가정 → active arm 이 done pose
    # tolerance 안으로 들어와 dwell_steps 동안 머물면 task 완료 판단.
    # auto_stop (정지 검사) 와 OR — 먼저 trigger 되는 게 종료. 모델이 done pose 까지
    # 정확히 안 가는 case 는 auto_stop fallback, done 통과만 잠깐 하는 case 는 dwell 로 차단.
    rest_done_enabled = rest_target is not None and len(rest_target) > 0
    rest_done_tolerance = float(os.environ.get("DONE_POSE_TOLERANCE_DEG", "10.0"))
    rest_done_dwell_steps = int(os.environ.get("DONE_POSE_DWELL_STEPS", "60"))  # 2초
    rest_done_min_steps = int(os.environ.get("DONE_POSE_MIN_STEPS", "60"))      # 2초 워밍업
    rest_done_dwell = 0
    rest_done_step = 0
    if rest_done_enabled:
        logger.info(
            "done-pose check on: tolerance=%.1f° dwell=%d steps min_steps=%d (sides=%s)",
            rest_done_tolerance, rest_done_dwell_steps, rest_done_min_steps,
            list(rest_target.keys()),
        )
    else:
        logger.info("done-pose check off (rest_target 없음 — auto-stop 만으로 종료)")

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

        # 2.1. telemetry 공유 — inference 가 read 한 obs 를 외부 (joint_stream_loop) 가
        # 재사용해 시리얼 bus 동시 점유 race 차단 (S14P31D101-363).
        if on_observation is not None:
            try:
                on_observation(obs_processed)
            except Exception:  # noqa: BLE001
                logger.exception("on_observation callback error — inference 진행 유지")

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
                if isinstance(exc, RuntimeError) and str(exc) == "AutoStopEarly":
                    return {"status": "done"}
                if _retry == 4:
                    raise
                logger.warning("send_action retry %d/5: %s", _retry + 1, exc)
                time.sleep(0.05)

        # 10.4 done pose 도달 검사 (S14P31D101-363) — active arm 이 done pose 안에 있는지.
        if rest_done_enabled:
            rest_done_step += 1
            if rest_done_step >= rest_done_min_steps:
                in_rest = True
                for side, target in rest_target.items():
                    prefix = f"{side}_"
                    for motor, tgt_pos in target.items():
                        key = f"{prefix}{motor}.pos"
                        present = last_robot_state.get(key)
                        # fallback: 단팔(single arm) 모드에서는 prefix가 없을 수 있음
                        if present is None:
                            present = last_robot_state.get(f"{motor}.pos")
                            
                        if present is None or hasattr(present, "shape"):
                            in_rest = False
                            break
                        if abs(float(present) - tgt_pos) > rest_done_tolerance:
                            in_rest = False
                            break
                    if not in_rest:
                        break
                if in_rest:
                    rest_done_dwell += 1
                    if rest_done_dwell >= rest_done_dwell_steps:
                        logger.info(
                            "done pose 도달 감지 (dwell=%d, step=%d) → done",
                            rest_done_dwell, rest_done_step,
                        )
                        return {"status": "done"}
                else:
                    rest_done_dwell = 0

        # 10.5 auto-stop 검사 (S14P31D101-363) — sent 와 last_robot_state 의 active arm 만 추적.
        if auto_stop_enabled:
            auto_stop_step += 1
            try:
                if bridge.arm_side == "both":
                    target_vec = [float(v) for k, v in sent.items()
                                  if k.endswith(".pos") and not hasattr(v, "shape")]
                    present_vec = [float(v) for k, v in last_robot_state.items()
                                   if k.endswith(".pos") and not hasattr(v, "shape")]
                else:
                    prefix = bridge.arm_side + "_"
                    target_vec = [float(v) for k, v in sent.items()
                                  if k.startswith(prefix) and k.endswith(".pos") and not hasattr(v, "shape")]
                    present_vec = [float(v) for k, v in last_robot_state.items()
                                   if k.startswith(prefix) and k.endswith(".pos") and not hasattr(v, "shape")]
                target_history.append(target_vec)
                present_history.append(present_vec)

                if (auto_stop_step > auto_stop_min_steps
                        and len(target_history) == auto_stop_window
                        and target_vec and present_vec):
                    tspan = max(max(col) - min(col) for col in zip(*target_history))
                    sspan = max(max(col) - min(col) for col in zip(*present_history))
                    if tspan < auto_stop_threshold and sspan < auto_stop_threshold:
                        logger.info(
                            "auto-stop: task 완료 감지 (tspan=%.2f°, sspan=%.2f°, step=%d) → done",
                            tspan, sspan, auto_stop_step,
                        )
                        return {"status": "done"}
            except Exception:  # noqa: BLE001
                logger.exception("auto-stop check error — inference 계속 진행")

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
