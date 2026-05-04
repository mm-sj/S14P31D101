"""S14P31D101-324 Coordinator 선응답 hook 단위 테스트.

실행:
    cd embedded
    .venv/bin/python -m unittest tests.test_pre_response_hook -v

검증 범위:
    1. TTS_PRE_RESPONSE=0 → play_file 미호출, False 반환
    2. TTS_PRE_RESPONSE=1 (default) + 캐시 존재 → play_file 1회, True 반환
    3. TTS_PRE_RESPONSE_DETERMINISTIC=1 → pick_pre_response_deterministic 호출
    4. 캐시 누락 (path is None) → play_file 미호출, False 반환, warning log
    5. play_file 예외 → False 반환, warning log (시연 안전성: 예외 전파 X)
    6. pick_pre_response_deterministic 동일 입력 시 같은 메시지/경로 반환 (deterministic 검증)
"""
from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from pipeline import coordinator


class _EnvCleanup(unittest.TestCase):
    """환경 변수가 테스트 간에 새지 않도록 setUp/tearDown 으로 보존."""

    KEYS = ("TTS_PRE_RESPONSE", "TTS_PRE_RESPONSE_DETERMINISTIC")

    def setUp(self) -> None:
        self._saved = {k: os.environ.get(k) for k in self.KEYS}
        for k in self.KEYS:
            os.environ.pop(k, None)

    def tearDown(self) -> None:
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


class HookDisabled(_EnvCleanup):
    @patch.object(coordinator, "play_file")
    @patch.object(coordinator, "pick_pre_response_cached")
    def test_returns_false_when_disabled(self, mock_pick, mock_play):
        os.environ["TTS_PRE_RESPONSE"] = "0"

        result = coordinator.maybe_play_pre_response()

        self.assertFalse(result)
        mock_pick.assert_not_called()
        mock_play.assert_not_called()


class HookEnabledHappyPath(_EnvCleanup):
    @patch.object(coordinator, "play_file")
    @patch.object(coordinator, "pick_pre_response_cached")
    def test_returns_true_and_plays_when_cache_exists(self, mock_pick, mock_play):
        # 운영 default = TTS_PRE_RESPONSE 미설정 → "1" 처리
        fake_path = MagicMock(spec=Path)
        fake_path.exists.return_value = True
        mock_pick.return_value = ("알겠어요, 확인 중이에요.", fake_path)

        result = coordinator.maybe_play_pre_response()

        self.assertTrue(result)
        mock_pick.assert_called_once_with("default")
        mock_play.assert_called_once_with(fake_path)

    @patch.object(coordinator, "play_file")
    @patch.object(coordinator, "pick_pre_response_deterministic")
    @patch.object(coordinator, "pick_pre_response_cached")
    def test_deterministic_mode_uses_deterministic_picker(self, mock_random, mock_det, mock_play):
        os.environ["TTS_PRE_RESPONSE_DETERMINISTIC"] = "1"
        fake_path = MagicMock(spec=Path)
        fake_path.exists.return_value = True
        mock_det.return_value = ("알겠어요, 확인 중이에요.", fake_path)

        result = coordinator.maybe_play_pre_response()

        self.assertTrue(result)
        mock_det.assert_called_once_with("default", index=0)
        mock_random.assert_not_called()  # 무작위 picker 호출 안 됨
        mock_play.assert_called_once_with(fake_path)


class HookCacheFallback(_EnvCleanup):
    @patch.object(coordinator, "play_file")
    @patch.object(coordinator, "pick_pre_response_cached")
    def test_returns_false_when_cache_path_none(self, mock_pick, mock_play):
        mock_pick.return_value = ("알겠어요, 확인 중이에요.", None)

        result = coordinator.maybe_play_pre_response()

        self.assertFalse(result)
        mock_play.assert_not_called()

    @patch.object(coordinator, "play_file")
    @patch.object(coordinator, "pick_pre_response_cached")
    def test_returns_false_when_cache_path_missing(self, mock_pick, mock_play):
        fake_path = MagicMock(spec=Path)
        fake_path.exists.return_value = False
        mock_pick.return_value = ("알겠어요, 확인 중이에요.", fake_path)

        result = coordinator.maybe_play_pre_response()

        self.assertFalse(result)
        mock_play.assert_not_called()


class HookExceptionSafety(_EnvCleanup):
    @patch.object(coordinator, "play_file", side_effect=RuntimeError("ffmpeg dead"))
    @patch.object(coordinator, "pick_pre_response_cached")
    def test_play_file_exception_does_not_propagate(self, mock_pick, _mock_play):
        """시연 안전성: TTS 실패가 LLM 호출 흐름을 죽이면 안 됨."""
        fake_path = MagicMock(spec=Path)
        fake_path.exists.return_value = True
        mock_pick.return_value = ("알겠어요, 확인 중이에요.", fake_path)

        result = coordinator.maybe_play_pre_response()  # raises 면 fail

        self.assertFalse(result)


class DeterministicPickerStable(unittest.TestCase):
    """pick_pre_response_deterministic 가 같은 입력에 같은 결과 (시연 일관성)."""

    def test_same_index_returns_same_text_and_path(self):
        from tts.engine.pre_response import pick_pre_response_deterministic

        text1, path1 = pick_pre_response_deterministic("default", 0)
        text2, path2 = pick_pre_response_deterministic("default", 0)

        self.assertEqual(text1, text2)
        self.assertEqual(path1, path2)

    def test_index_overflow_wraps(self):
        from tts.engine.pre_response import (
            PRE_RESPONSES,
            pick_pre_response_deterministic,
        )
        n = len(PRE_RESPONSES["default"])

        text_a, _ = pick_pre_response_deterministic("default", 0)
        text_b, _ = pick_pre_response_deterministic("default", n)  # wrap-around

        self.assertEqual(text_a, text_b)


if __name__ == "__main__":
    unittest.main()
