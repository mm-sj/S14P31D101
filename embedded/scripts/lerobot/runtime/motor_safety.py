"""Feetech 모터 안전 patch (record/teleop/goto_rest 공통).

`apply_goal_sync_on_enable_torque_patch()` 만 분리해서, record_with_safety
의 무거운 의존(LeRobotDataset, camera_daemon, ZMQ 등) 없이 단발성
도구(goto_rest, goto_follower_pose 등)에서도 import 가능하게 한다.

근본 문제 — bug 002 (시도 C) 참고:
- STS3215 모터는 `Goal_Position` 이 RAM 에 잔존.
- `configure()` 내부 `torque_disabled()` 컨텍스트 exit 시 raw
  `enable_torque()` 가 호출되면, 모터는 RAM 에 남아 있던 직전
  `Goal_Position` 으로 즉시 점프 ('벌떡').
- 이 patch 는 `FeetechMotorsBus.enable_torque` 를 monkey-patch 해서,
  호출 직전에 `Goal_Position = Present_Position` 으로 한 번 동기화.
"""

from __future__ import annotations


def apply_goal_sync_on_enable_torque_patch() -> None:
    """Sync Goal_Position = Present_Position before enabling torque.

    When torque is re-enabled (e.g. after configure()), the motor snaps to
    its last Goal_Position which may differ from the current position,
    causing the arm to jerk violently ("벌떡").  This patch reads the
    current position and writes it as Goal before enabling torque.

    환경변수 `GOAL_SYNC_DEBUG=1` 을 설정하면 각 enable_torque 호출의
    sync 결과(present/이전 Goal 차이, 실패 여부)를 stderr 로 보고한다.
    """
    import os
    import sys

    from lerobot.motors.feetech import FeetechMotorsBus

    original_enable = FeetechMotorsBus.enable_torque
    debug = os.environ.get("GOAL_SYNC_DEBUG", "").strip() not in {"", "0", "false", "no"}

    def patched_enable_torque(self, motors=None, num_retry=0):
        sync_ok = False
        sync_err: Exception | None = None
        present_summary = None
        goal_before_summary = None
        try:
            motor_list = self._get_motors_list(motors)
            if debug:
                try:
                    goal_before = self.sync_read("Goal_Position", motor_list, normalize=False)
                    goal_before_summary = goal_before
                except Exception as e:
                    goal_before_summary = f"<read fail: {e!r}>"
            present = self.sync_read("Present_Position", motor_list, normalize=False)
            present_summary = present
            self.sync_write("Goal_Position", present, normalize=False)
            sync_ok = True
        except Exception as e:
            sync_err = e
        if debug:
            tag = "[goal_sync]"
            if sync_ok:
                print(
                    f"{tag} ok motors={motors!r} present={present_summary} "
                    f"goal_before={goal_before_summary}",
                    file=sys.stderr, flush=True,
                )
            else:
                print(
                    f"{tag} FAIL motors={motors!r} err={sync_err!r} "
                    f"-> raw enable_torque 진입 (벌떡 가능)",
                    file=sys.stderr, flush=True,
                )
        return original_enable(self, motors, num_retry=num_retry)

    FeetechMotorsBus.enable_torque = patched_enable_torque
    if debug:
        print("[goal_sync] FeetechMotorsBus.enable_torque patched (debug ON)", file=sys.stderr, flush=True)
