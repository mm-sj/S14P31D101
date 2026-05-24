"""record_loop 우회 + bridge 통합 inference 루프.

lerobot.scripts.lerobot_record.record_loop (line 280-429) 의 policy 경로를
재현하면서 bridge.process_observation / process_action 을 끼워넣음.

v4.2 fix:
- 에피소드 시작 시 policy.reset() + preprocessor.reset() + postprocessor.reset()
  명시 호출 (record_loop 의 331-335 패턴 유지)
- predict_action 사용 (ACT fastpath patch 자동 적용, record_with_safety.py:106-162)
- build_dataset_frame(features, frame, prefix=OBS_STR/ACTION) 정식 사용
- dataset.add_frame(frame_with_task_inside) — task 는 frame 안에 포함

v4.3 fix (task done logic 통합):
- 기존 auto_stop + rest_done 두 갈래를 _check_task_done() 으로 통합.
- 종료 조건 순서:
  1. min_time 전에는 종료 금지
  2. min_time 이후 stable 검사 시작
     (최근 stable_hold_time 동안 관절 변화량 ≤ threshold)
  3. end_pose JSON 이 있으면 현재 자세가 end_pose 근처인지도 확인
  4. 2·3 모두 만족 → early_stable 로 종료
  5. max_time 도달 시 강제 종료 (done)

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


# ---------------------------------------------------------------------------
# Task done checker
# ---------------------------------------------------------------------------

class TaskDoneChecker:
    """통합 task 종료 판정기 (v4.3).

    종료 결정 흐름:
    ┌─ elapsed < min_time          → 종료 불가 (조기 종료 방지)
    ├─ elapsed >= min_time
    │   ├─ stable 검사 (최근 stable_hold_steps 동안 관절 변화량 ≤ threshold)
    │   ├─ end_pose 검사 (JSON 있을 때만, 현재 자세가 end_pose ± tolerance 이내)
    │   └─ 두 조건 모두 만족 → early_stable 반환
    └─ elapsed >= max_time         → timeout 강제 종료

    파라미터 (환경변수 오버라이드 가능):
        TASK_MIN_TIME_S         : 최소 실행 시간 (초, default 2.0)
        TASK_MAX_TIME_S         : 최대 실행 시간 (초) — run_inference 의 control_time_s 와 동일
        TASK_STABLE_HOLD_TIME_S : stable 유지 시간 (초, default 2.0)
        TASK_STABLE_THRESHOLD   : 관절 변화 임계값 (°, default 1.5)
        TASK_END_POSE_TOLERANCE : end_pose 근접 허용 오차 (°, default 10.0)
    """

    def __init__(
        self,
        fps: int,
        max_time_s: float,
        end_pose: dict[str, dict[str, float]] | None,
        arm_side: str,
    ) -> None:
        self.fps = fps
        self.end_pose = end_pose  # {side: {motor: deg}} or None
        self.arm_side = arm_side

        # 환경변수로 미세 조정 가능
        self.min_time_s = float(os.environ.get("TASK_MIN_TIME_S", "2.0"))
        self.max_time_s = float(os.environ.get("TASK_MAX_TIME_S", str(max_time_s)))
        self.stable_hold_s = float(os.environ.get("TASK_STABLE_HOLD_TIME_S", "2.0"))
        self.threshold = float(os.environ.get("TASK_STABLE_THRESHOLD", "1.5"))
        # default 20.0°: ACT 정책이 done_pose ±10° 안에 정확히 못 들어오는 분포 흡수.
        # 10°였을 때 stable + end_pose AND 조건이 영영 안 만족돼 max_time까지 대기하는
        # 운영 회귀 발생 (S14P31D101-363).
        self.end_pose_tol = float(os.environ.get("TASK_END_POSE_TOLERANCE", "20.0"))

        self.stable_hold_steps = max(1, int(self.stable_hold_s * fps))

        # 슬라이딩 윈도우: 각 관절의 최신 present 값 이력
        self._joint_history: deque[list[float]] = deque(maxlen=self.stable_hold_steps)

        end_pose_sides = list(end_pose.keys()) if end_pose else []
        logger.info(
            "TaskDoneChecker: min=%.1fs stable_hold=%.1fs(%dstep) threshold=%.2f° "
            "end_pose_sides=%s end_pose_tol=%.1f° max=%.1fs",
            self.min_time_s, self.stable_hold_s, self.stable_hold_steps,
            self.threshold, end_pose_sides, self.end_pose_tol, self.max_time_s,
        )

    # ------------------------------------------------------------------
    # 내부 헬퍼
    # ------------------------------------------------------------------

    def _active_joint_values(self, robot_state: dict[str, float]) -> list[float]:
        """active arm 의 관절 present 값 리스트 추출."""
        if self.arm_side == "both":
            return [
                float(v) for k, v in robot_state.items()
                if k.endswith(".pos") and not hasattr(v, "shape")
            ]
        prefix = self.arm_side + "_"
        return [
            float(v) for k, v in robot_state.items()
            if k.startswith(prefix) and k.endswith(".pos") and not hasattr(v, "shape")
        ]

    def _is_stable(self) -> bool:
        """히스토리 윈도우가 꽉 찼고, 각 관절의 span ≤ threshold 이면 True."""
        if len(self._joint_history) < self.stable_hold_steps:
            return False
        try:
            for col in zip(*self._joint_history):
                if max(col) - min(col) > self.threshold:
                    return False
            return True
        except Exception:  # noqa: BLE001
            return False

    def _is_near_end_pose(self, robot_state: dict[str, float]) -> bool:
        """end_pose 가 없으면 True (조건 면제). 있으면 active side 모두 확인."""
        if not self.end_pose:
            return True
        for side, target in self.end_pose.items():
            prefix = f"{side}_"
            for motor, tgt in target.items():
                key = f"{prefix}{motor}.pos"
                present = robot_state.get(key)
                # 단팔 모드 fallback (prefix 없음)
                if present is None:
                    present = robot_state.get(f"{motor}.pos")
                if present is None or hasattr(present, "shape"):
                    return False
                if abs(float(present) - tgt) > self.end_pose_tol:
                    return False
        return True

    # ------------------------------------------------------------------
    # 디버그 진단 (TASK_DEBUG_POSE_DIAG=1 또는 TASK_DEBUG_CSV=<path>)
    # ------------------------------------------------------------------

    def _pose_diff_rows(self, robot_state: dict[str, float]) -> list[tuple[str, float, float, float]]:
        """[(key, present, target, abs_diff), ...] — end_pose 있을 때만."""
        rows = []
        if not self.end_pose:
            return rows
        for side, target in self.end_pose.items():
            prefix = f"{side}_"
            for motor, tgt in target.items():
                key = f"{prefix}{motor}.pos"
                present = robot_state.get(key)
                if present is None:
                    present = robot_state.get(f"{motor}.pos")
                if present is None or hasattr(present, "shape"):
                    continue
                p = float(present)
                rows.append((key, p, float(tgt), abs(p - float(tgt))))
        return rows

    def _diag_one_liner(self, elapsed: float, robot_state: dict[str, float]) -> str:
        """진단 한 줄: stable 상태 + end_pose pass/fail 요약 + worst motor."""
        # stable span
        span_str = "-"
        if len(self._joint_history) >= 2:
            try:
                spans = [max(col) - min(col) for col in zip(*self._joint_history)]
                span_str = f"{max(spans):.2f}"
            except Exception:  # noqa: BLE001
                pass
        stable_flag = "Y" if self._is_stable() else "N"

        rows = self._pose_diff_rows(robot_state)
        if not rows:
            return f"t={elapsed:.1f}s stable={stable_flag} span={span_str} end_pose=skip"
        passed = sum(1 for _, _, _, d in rows if d <= self.end_pose_tol)
        worst = max(rows, key=lambda r: r[3])
        return (
            f"t={elapsed:.1f}s stable={stable_flag} span={span_str}/thr={self.threshold:.1f} "
            f"end_pose={passed}/{len(rows)} (tol={self.end_pose_tol:.1f}°) "
            f"worst={worst[0]} present={worst[1]:.1f} tgt={worst[2]:.1f} Δ={worst[3]:.1f}°"
        )

    def _maybe_log_diag(self, elapsed: float, robot_state: dict[str, float]) -> None:
        """매 ~1초마다 stdout 진단 + CSV append (환경변수 토글)."""
        diag_env = os.environ.get("TASK_DEBUG_POSE_DIAG", "").strip().lower()
        csv_path = os.environ.get("TASK_DEBUG_CSV", "").strip()
        if not (diag_env in ("1", "true", "yes") or csv_path):
            return

        if not hasattr(self, "_diag_step"):
            self._diag_step = 0
            self._csv_init = False
        self._diag_step += 1

        # stdout: 1초마다
        if diag_env in ("1", "true", "yes") and self._diag_step % max(1, self.fps) == 0:
            logger.info("[pose-diag] %s", self._diag_one_liner(elapsed, robot_state))

        # CSV: 매 step
        if csv_path:
            try:
                rows = self._pose_diff_rows(robot_state)
                if rows:
                    if not self._csv_init:
                        with open(csv_path, "w") as f:
                            f.write("elapsed,motor,present,target,abs_diff\n")
                        self._csv_init = True
                    with open(csv_path, "a") as f:
                        for key, p, t, d in rows:
                            f.write(f"{elapsed:.3f},{key},{p:.3f},{t:.3f},{d:.3f}\n")
            except Exception as exc:  # noqa: BLE001
                logger.warning("TASK_DEBUG_CSV write failed: %s", exc)

    # ------------------------------------------------------------------
    # 공개 API
    # ------------------------------------------------------------------

    def update(self, robot_state: dict[str, float]) -> None:
        """매 스텝 호출 — 관절 이력 업데이트."""
        joints = self._active_joint_values(robot_state)
        if joints:
            self._joint_history.append(joints)

    def check(self, elapsed: float, robot_state: dict[str, float]) -> str | None:
        """종료 여부 판정.

        Returns:
            "early_stable" : min_time 이후 stable + end_pose 조건 만족
            "timeout"      : max_time 초과 강제 종료
            None           : 아직 종료 불가
        """
        self._maybe_log_diag(elapsed, robot_state)

        # 규칙 6: max_time 강제 종료 (while 루프 탈출 전 마지막 check 에서 잡힘)
        if elapsed >= self.max_time_s:
            logger.info("task done: timeout (elapsed=%.1fs >= max=%.1fs)", elapsed, self.max_time_s)
            logger.info("[pose-diag final/timeout] %s", self._diag_one_liner(elapsed, robot_state))
            return "timeout"

        # 규칙 1: min_time 미만 → 종료 불가
        if elapsed < self.min_time_s:
            return None

        # 규칙 2~4: stable + end_pose 검사
        if self._is_stable() and self._is_near_end_pose(robot_state):
            logger.info(
                "task done: early_stable (elapsed=%.1fs, hold=%.1fs, thr=%.2f°, end_pose=%s)",
                elapsed, self.stable_hold_s, self.threshold,
                "checked" if self.end_pose else "skip",
            )
            logger.info("[pose-diag final/early_stable] %s", self._diag_one_liner(elapsed, robot_state))
            return "early_stable"

        return None


# ---------------------------------------------------------------------------
# Main inference loop
# ---------------------------------------------------------------------------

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
    """30Hz inference 루프. record_loop 핵심 책무 + bridge 통합.

    Args:
        rest_target: end_pose JSON (follower_{side}_done_pose.json) 로드 결과.
                     None 이면 자세 근접 검사 없이 stable 만으로 종료.
        control_time_s: max_time (= EPISODE_TIME_S 환경변수).
    """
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

    # === v4.3 통합 종료 판정기 ===
    done_checker = TaskDoneChecker(
        fps=fps,
        max_time_s=control_time_s,
        end_pose=rest_target,   # None 이면 자세 검사 생략
        arm_side=bridge.arm_side,
    )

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
                if estop_check():
                    return {"status": "estop"}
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

        # 10.5 통합 종료 판정 (v4.3, 규칙 1~6)
        # ─ 매 스텝 관절 이력 업데이트 후 체크
        # ─ early_stable : min_time 경과 + stable_hold 충족 (+ end_pose 근접 선택)
        # ─ timeout      : max_time 도달 (while 조건도 잡히나 마지막 tick 보장용)
        done_checker.update(last_robot_state)
        elapsed = time.perf_counter() - start_episode_t
        done_reason = done_checker.check(elapsed, last_robot_state)
        if done_reason is not None:
            # 11. dataset frame flush (종료 직전 마지막 frame 저장)
            if dataset is not None:
                try:
                    action_frame = build_dataset_frame(dataset.features, action_values, prefix=ACTION)
                    frame = {**observation_frame, **action_frame, "task": single_task}
                    dataset.add_frame(frame)
                except (IndexError, KeyError, TypeError) as exc:
                    logger.warning("dataset.add_frame skip (shape mismatch): %s", exc)
            return {"status": "done", "reason": done_reason}

        # 11. dataset frame — bridge 이후 단팔 schema 기준 (dataset.features 와 정합)
        # shape mismatch 발생 시 매 step stdout 도배 방지 — 첫 1회만 warn, 이후 skip
        # (inference 자체에 영향 없음. dataset 기록은 디버깅/회귀용)
        if dataset is not None:
            try:
                action_frame = build_dataset_frame(dataset.features, action_values, prefix=ACTION)
                frame = {**observation_frame, **action_frame, "task": single_task}
                dataset.add_frame(frame)
            except (IndexError, KeyError, TypeError) as exc:
                if not getattr(run_inference, "_warned_shape_mismatch", False):
                    logger.warning("dataset.add_frame skip (shape mismatch): %s — 이후 동일 에러는 silently skip", exc)
                    run_inference._warned_shape_mismatch = True

        # 12. timing 유지 (30Hz)
        dt_s = time.perf_counter() - start_loop_t
        sleep_time_s = 1.0 / fps - dt_s
        if sleep_time_s < 0:
            logger.warning(
                f"Inference loop slower ({1 / dt_s:.1f} Hz) than target FPS ({fps} Hz)."
            )
        precise_sleep(max(sleep_time_s, 0.0))

        timestamp = time.perf_counter() - start_episode_t

    # while 이 정상 탈출한 경우 (max_time 초과) — 규칙 6 fallback
    logger.info("task done: max_time reached (control_time_s=%.1f)", control_time_s)
    return {"status": "done", "reason": "timeout"}
