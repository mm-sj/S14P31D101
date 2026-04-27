"""voice.state ↔ vision.perception_bus 통합 시나리오 (모킹 기반).

상태머신 콜백이 perception_bus.latest()를 정상적으로 사용할 수 있는지 검증.
실제 publisher/consumer 배선은 별 티켓 범위.

실행:
    cd embedded
    uv run python -m unittest tests.voice.test_state_integration -v
"""
from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from voice.state import VoiceState, VoiceStateMachine


class StateCallbackUsesPerception(unittest.TestCase):
    def test_callback_receives_latest_perception_on_each_transition(self):
        sm = VoiceStateMachine()
        perception_bus = MagicMock()
        perception_bus.latest.side_effect = [
            {"objects": [{"label": "cup"}]},      # WAKE 시점
            {"objects": [{"label": "cup", "v": 2}]},  # LISTENING 시점
            None,  # IDLE 복귀 시점 (stale 가정)
        ]

        captured: list[tuple[VoiceState, dict | None]] = []

        def on_state_change(old: VoiceState, new: VoiceState) -> None:
            perception = perception_bus.latest(stale_after=2.0)
            captured.append((new, perception))

        sm.subscribe(on_state_change)

        sm.transition(VoiceState.WAKE)
        sm.transition(VoiceState.LISTENING)
        sm.transition(VoiceState.IDLE)

        self.assertEqual(perception_bus.latest.call_count, 3)
        self.assertEqual(captured[0][0], VoiceState.WAKE)
        self.assertEqual(captured[0][1], {"objects": [{"label": "cup"}]})
        self.assertEqual(captured[1][0], VoiceState.LISTENING)
        self.assertEqual(captured[1][1], {"objects": [{"label": "cup", "v": 2}]})
        self.assertEqual(captured[2][0], VoiceState.IDLE)
        self.assertIsNone(captured[2][1])

    def test_perception_failure_in_callback_does_not_break_state(self):
        sm = VoiceStateMachine()
        perception_bus = MagicMock()
        perception_bus.latest.side_effect = RuntimeError("yolo down")

        def on_state_change(old: VoiceState, new: VoiceState) -> None:
            perception_bus.latest(stale_after=2.0)

        sm.subscribe(on_state_change)
        sm.transition(VoiceState.WAKE)

        # 콜백 예외가 격리되어 상태머신 전이는 정상 반영되어야 함
        self.assertEqual(sm.current, VoiceState.WAKE)


if __name__ == "__main__":
    unittest.main()
