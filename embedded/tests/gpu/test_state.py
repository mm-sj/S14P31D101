"""상태 전이 불변식 테스트.

실행:
    uv run python -m unittest tests.gpu.test_state -v
"""
from __future__ import annotations

import unittest

from gpu.state import GpuState, StateTransitionError, assert_transition


class StateTransitions(unittest.TestCase):
    def test_idle_to_ollama_allowed(self):
        assert_transition(GpuState.IDLE, GpuState.OLLAMA_RUNNING)

    def test_idle_to_act_allowed(self):
        assert_transition(GpuState.IDLE, GpuState.ACT_RUNNING)

    def test_ollama_to_idle_allowed(self):
        assert_transition(GpuState.OLLAMA_RUNNING, GpuState.IDLE)

    def test_act_to_idle_allowed(self):
        assert_transition(GpuState.ACT_RUNNING, GpuState.IDLE)

    def test_direct_ollama_to_act_forbidden(self):
        with self.assertRaises(StateTransitionError):
            assert_transition(GpuState.OLLAMA_RUNNING, GpuState.ACT_RUNNING)

    def test_direct_act_to_ollama_forbidden(self):
        with self.assertRaises(StateTransitionError):
            assert_transition(GpuState.ACT_RUNNING, GpuState.OLLAMA_RUNNING)

    def test_same_state_noop(self):
        assert_transition(GpuState.IDLE, GpuState.IDLE)
        assert_transition(GpuState.OLLAMA_RUNNING, GpuState.OLLAMA_RUNNING)


if __name__ == "__main__":
    unittest.main()
