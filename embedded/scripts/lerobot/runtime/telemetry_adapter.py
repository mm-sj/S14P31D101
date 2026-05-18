"""텔레메트리 전용 모터 위치 read. 카메라 부담 없이 20Hz 송출용.

v4.2 Codex Q5 fix: `robot.get_observation()` 은 카메라도 읽음 (so_follower.py:178-194).
20Hz × 3cams 부담 회피 위해 `.bus.sync_read` 만 호출하는 어댑터 분리.
lerobot 내부 API (`robot.bus.sync_read`) 의존을 본 파일 하나에 격리 — 버전업
시 이 함수만 수정하면 됨.
"""
from __future__ import annotations


def read_joint_positions(robot) -> dict[str, float]:
    """현재 모터 위치만 dict 로 반환. 카메라는 안 건드림.

    Returns:
        BiSOFollower      → {"left_xxx.pos", "right_xxx.pos", ...}
        SOFollower (단팔) → {"xxx.pos", ...}  (fallback, 사실상 daemon 운영 시
                            bi_so_follower 항상 빌드므로 도달 안 함)
    """
    # BiSOFollower: 양팔 분리 read
    if hasattr(robot, "left_arm") and hasattr(robot, "right_arm"):
        res = {}
        # Left arm
        try:
            left_present = robot.left_arm.bus.sync_read("Present_Position")
            res.update({f"left_{k}": float(v) for k, v in left_present.items()})
        except Exception as e:
            import logging
            logging.getLogger("telemetry").debug(f"Left arm telemetry read failed: {e}")
            
        # Right arm
        try:
            right_present = robot.right_arm.bus.sync_read("Present_Position")
            res.update({f"right_{k}": float(v) for k, v in right_present.items()})
        except Exception as e:
            import logging
            logging.getLogger("telemetry").debug(f"Right arm telemetry read failed: {e}")
            
        return res

    # SOFollower fallback
    present = robot.bus.sync_read("Present_Position")
    return {k: float(v) for k, v in present.items()}
