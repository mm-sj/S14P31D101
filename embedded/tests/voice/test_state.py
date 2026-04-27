"""voice.state 단위 테스트.

실행:
    cd embedded
    uv run python -m unittest tests.voice.test_state -v
"""
from __future__ import annotations

import unittest

from voice.state import VoiceState, VoiceStateMachine


class InitialState(unittest.TestCase):
    def test_initial_is_idle(self):
        sm = VoiceStateMachine()
        self.assertEqual(sm.current, VoiceState.IDLE)


class Transitions(unittest.TestCase):
    def test_four_transitions_invoke_callback_four_times(self):
        sm = VoiceStateMachine()
        events: list[tuple[VoiceState, VoiceState]] = []
        sm.subscribe(lambda old, new: events.append((old, new)))

        sm.transition(VoiceState.WAKE)
        sm.transition(VoiceState.LISTENING)
        sm.transition(VoiceState.RESPONDING)
        sm.transition(VoiceState.IDLE)

        self.assertEqual(len(events), 4)
        self.assertEqual(events[0], (VoiceState.IDLE, VoiceState.WAKE))
        self.assertEqual(events[1], (VoiceState.WAKE, VoiceState.LISTENING))
        self.assertEqual(events[2], (VoiceState.LISTENING, VoiceState.RESPONDING))
        self.assertEqual(events[3], (VoiceState.RESPONDING, VoiceState.IDLE))
        self.assertEqual(sm.current, VoiceState.IDLE)

    def test_same_state_transition_is_ignored(self):
        sm = VoiceStateMachine()
        events: list[tuple[VoiceState, VoiceState]] = []
        sm.subscribe(lambda old, new: events.append((old, new)))

        sm.transition(VoiceState.IDLE)  # 이미 IDLE
        self.assertEqual(events, [])

        sm.transition(VoiceState.WAKE)
        sm.transition(VoiceState.WAKE)  # 이미 WAKE
        self.assertEqual(len(events), 1)


class CallbackIsolation(unittest.TestCase):
    def test_subscriber_exception_does_not_block_others(self):
        sm = VoiceStateMachine()
        called: list[str] = []

        def bad(old, new):
            called.append("bad")
            raise RuntimeError("boom")

        def good(old, new):
            called.append("good")

        sm.subscribe(bad)
        sm.subscribe(good)
        sm.transition(VoiceState.WAKE)

        self.assertIn("bad", called)
        self.assertIn("good", called)


class Reentrance(unittest.TestCase):
    def test_callback_can_call_transition_without_deadlock(self):
        sm = VoiceStateMachine()
        events: list[tuple[VoiceState, VoiceState]] = []

        def chain(old, new):
            events.append((old, new))
            # WAKE에 도달하면 한 번 더 LISTENING으로 전이
            if new == VoiceState.WAKE:
                sm.transition(VoiceState.LISTENING)

        sm.subscribe(chain)
        sm.transition(VoiceState.WAKE)

        # 콜백 안 transition()이 데드락 없이 완료되어야 함
        self.assertEqual(sm.current, VoiceState.LISTENING)
        self.assertEqual(len(events), 2)


if __name__ == "__main__":
    unittest.main()
