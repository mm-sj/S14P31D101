"""정책 ↔ bi_so_follower 양방향 키 변환 레이어.

Q1+Q2 결정: daemon 은 항상 bi_so_follower 사용. ARM_SIDE 만 다름.
  - ARM_SIDE=both  : 정책 키 == robot 키 (passthrough)
  - ARM_SIDE=left  : 정책은 unprefixed 키 기대, robot 은 left_*/right_* 노출
  - ARM_SIDE=right : 좌우 대칭

Bridge 가 inference_loop 안에서 양방향 변환을 담당.

핵심 룰 (handoff §11 Q3-b):
  단팔 정책 inference 중 반대편 팔은 "현재 위치 hold" — bridge.process_action
  이 last_robot_state 로 반대편 모터 키를 그대로 채움 → 양팔 robot 의 send_action
  가 반대편 팔에 Goal=Present 송출 → 정지 유지.
"""
from __future__ import annotations
from typing import Protocol


# 양팔 robot 의 카메라 키 → 단팔 정책의 카메라 키 매핑.
# Phase 3 의 _build_dataset_features 와 동일 규칙 유지.
CAM_BIMANUAL_TO_SINGLE: dict[str, dict[str, str]] = {
    "left":  {"left_front": "front",  "left_wrist":  "wrist_left"},
    "right": {"left_front": "front",  "right_wrist": "wrist_right"},
}


class Bridge(Protocol):
    arm_side: str

    def process_observation(self, obs: dict) -> dict: ...
    def process_action(self, action: dict, last_robot_state: dict) -> dict: ...
    def reset(self) -> None: ...


class PassthroughBridge:
    """ARM_SIDE=both — observation/action 변환 없음."""
    arm_side = "both"

    def process_observation(self, obs: dict) -> dict:
        return obs

    def process_action(self, action: dict, last_robot_state: dict) -> dict:
        return action

    def reset(self) -> None:
        pass


class SingleArmBridge:
    """ARM_SIDE=left or right — prefix 떼기/붙이기 + 반대편 hold."""

    def __init__(self, arm_side: str) -> None:
        assert arm_side in ("left", "right"), f"SingleArmBridge requires left|right, got {arm_side!r}"
        self.arm_side = arm_side
        self._prefix = f"{arm_side}_"
        self._other_prefix = f"{'right' if arm_side == 'left' else 'left'}_"
        self._cam_rename = CAM_BIMANUAL_TO_SINGLE[arm_side]
        self._held_positions = {}

    def process_observation(self, obs: dict) -> dict:
        """양팔 robot 의 raw obs (left_xxx/right_xxx prefix) → 단팔 정책 키."""
        result = {}
        for key, value in obs.items():
            # 카메라 키 rename 우선 (left_front → front 등)
            if key in self._cam_rename:
                result[self._cam_rename[key]] = value
                continue
            # 모터 키 prefix 떼기 (left_shoulder_pan.pos → shoulder_pan.pos)
            if key.startswith(self._prefix):
                result[key[len(self._prefix):]] = value
            # 반대편 키는 정책에 안 보냄 (drop)
        return result

    def process_action(self, action: dict, last_robot_state: dict) -> dict:
        """정책 출력 (unprefixed) → 양팔 robot 명령 (prefixed + 반대편 hold).

        Args:
            action: policy.select_action 결과 (postprocessor 후), unprefixed 키.
                    예: {"shoulder_pan.pos": 0.5, ...}
            last_robot_state: 직전 robot.get_observation() 의 모터 키 부분.
                    bi_so_follower 가 노출한 prefix 키. 반대편 hold 용도.
                    예: {"left_shoulder_pan.pos": ..., "right_shoulder_pan.pos": ...}

        Returns:
            bi_so_follower.send_action 에 넘길 dict.
            활성 팔: 정책 출력에 prefix 부여.
            반대편 팔: last_robot_state 의 반대편 값 그대로 (= 현재 위치 hold).
        """
        result = {}
        # 활성 팔: 정책 출력에 prefix 부여
        for key, value in action.items():
            result[self._prefix + key] = value
        # 반대편 팔: 최초 측정값으로 계속 고정 (= 잡음 추적(jitter) 방지)
        for key, value in last_robot_state.items():
            if key.startswith(self._other_prefix):
                if key not in self._held_positions:
                    self._held_positions[key] = value
                result[key] = self._held_positions[key]
        return result

    def reset(self) -> None:
        """held position 캐시를 비워 다음 첫 tick 의 측정값으로 재초기화."""
        self._held_positions.clear()


def make_bridge(arm_side: str) -> Bridge:
    """ARM_SIDE 값에 따른 적절한 bridge 생성."""
    if arm_side == "both":
        return PassthroughBridge()
    if arm_side in ("left", "right"):
        return SingleArmBridge(arm_side)
    raise ValueError(f"unknown ARM_SIDE: {arm_side!r} (left|right|both 만 지원)")
