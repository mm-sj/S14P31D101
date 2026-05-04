"""S14P31D101-324 preflight.warm_start 단위 테스트.

실행:
    cd embedded
    .venv/bin/python -m unittest tests.test_preflight -v

검증 범위:
    1. WARMSTART=0 (enable=False) → 즉시 skipped=True 반환, STT/LLM/TTS 건드리지 않음
    2. 정상 경로 → STT/LLM/TTS 단계별 dict 키 + 값 타입
    3. STT/LLM 호출 시 인스턴스 args + think=False/max_retries=0 전달 검증
    4. LLM fallback 응답 → llm_warm_retried=True (319 raw='' 모니터 입력)
    5. STT/LLM 예외 → 누락 처리 + 다른 단계 진행
    6. 실 캐시 디렉토리 무결성 (10개 mp3 존재, pre_response.PRE_RESPONSES 합산과 일치)
"""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np

from llm.validation import FALLBACK_RESPONSE
import preflight
from preflight import warm_start


def _make_mock_stt():
    stt = SimpleNamespace(
        _language="ko",
        _beam_size=1,
        _vad_filter_internal=True,
        _hotwords=None,
        _model=MagicMock(),
    )
    stt._model.transcribe = MagicMock(return_value=([], None))
    return stt


def _make_mock_reasoner(reason_return=None):
    reasoner = SimpleNamespace()
    reasoner.reason = MagicMock(
        return_value=reason_return or {"action": "speak_only", "tts_text": "안녕하세요!"}
    )
    return reasoner


def _stub_mp3_to_pcm(_path):
    return np.zeros((1024, 2)), 48000


class WarmStartDisabled(unittest.TestCase):
    def test_returns_skipped_without_calling_components(self):
        stt = _make_mock_stt()
        reasoner = _make_mock_reasoner()

        result = warm_start(stt, reasoner, enable=False)

        self.assertEqual(result, {"skipped": True, "reason": "WARMSTART=0"})
        stt._model.transcribe.assert_not_called()
        reasoner.reason.assert_not_called()


class WarmStartHappyPath(unittest.TestCase):
    @patch.object(preflight, "_mp3_to_pcm", side_effect=_stub_mp3_to_pcm)
    def test_returns_expected_keys(self, _mock):
        stt = _make_mock_stt()
        reasoner = _make_mock_reasoner()

        result = warm_start(stt, reasoner, enable=True)

        self.assertFalse(result["skipped"])
        # STT
        self.assertIsInstance(result["stt_cold_sec"], float)
        self.assertGreaterEqual(result["stt_cold_sec"], 0)
        # LLM
        self.assertIsInstance(result["llm_warm_sec"], float)
        self.assertGreaterEqual(result["llm_warm_sec"], 0)
        self.assertFalse(result["llm_warm_retried"])
        # TTS
        self.assertIsInstance(result["tts_cache_count"], int)
        self.assertIsInstance(result["tts_cache_expected"], int)

    @patch.object(preflight, "_mp3_to_pcm", side_effect=_stub_mp3_to_pcm)
    def test_stt_called_with_instance_args(self, _mock):
        """stt 인스턴스 args (beam/vad/hotwords) 가 transcribe 호출에 그대로 전달."""
        stt = _make_mock_stt()
        stt._beam_size = 5
        stt._hotwords = "컵 펜"
        stt._vad_filter_internal = True
        reasoner = _make_mock_reasoner()

        warm_start(stt, reasoner, enable=True)

        call_kwargs = stt._model.transcribe.call_args.kwargs
        self.assertEqual(call_kwargs["language"], "ko")
        self.assertEqual(call_kwargs["beam_size"], 5)
        self.assertTrue(call_kwargs["vad_filter"])
        self.assertEqual(call_kwargs["hotwords"], "컵 펜")

    @patch.object(preflight, "_mp3_to_pcm", side_effect=_stub_mp3_to_pcm)
    def test_llm_called_with_think_false_and_no_retry(self, _mock):
        """LLM warm 호출 시 think=False + max_retries=0 (302/319 권고)."""
        stt = _make_mock_stt()
        reasoner = _make_mock_reasoner()

        warm_start(stt, reasoner, enable=True)

        call_kwargs = reasoner.reason.call_args.kwargs
        self.assertIs(call_kwargs["think"], False)
        self.assertEqual(call_kwargs["max_retries"], 0)
        self.assertEqual(call_kwargs["command_text"], "안녕")


class WarmStartFallbackDetection(unittest.TestCase):
    @patch.object(preflight, "_mp3_to_pcm", side_effect=_stub_mp3_to_pcm)
    def test_llm_fallback_response_marks_retried(self, _mock):
        """reason() 가 FALLBACK_RESPONSE 반환 시 llm_warm_retried=True (319 모니터)."""
        stt = _make_mock_stt()
        reasoner = _make_mock_reasoner(reason_return=dict(FALLBACK_RESPONSE))

        result = warm_start(stt, reasoner, enable=True)

        self.assertTrue(result["llm_warm_retried"])


class WarmStartExceptionIsolation(unittest.TestCase):
    @patch.object(preflight, "_mp3_to_pcm", side_effect=_stub_mp3_to_pcm)
    def test_stt_exception_does_not_break_other_stages(self, _mock):
        stt = _make_mock_stt()
        stt._model.transcribe.side_effect = RuntimeError("CT2 boom")
        reasoner = _make_mock_reasoner()

        result = warm_start(stt, reasoner, enable=True)

        self.assertIsNone(result["stt_cold_sec"])
        self.assertIn("stt_error", result)
        self.assertIn("CT2 boom", result["stt_error"])
        self.assertIsInstance(result["llm_warm_sec"], float)
        self.assertIsInstance(result["tts_cache_count"], int)

    @patch.object(preflight, "_mp3_to_pcm", side_effect=_stub_mp3_to_pcm)
    def test_llm_exception_does_not_break_other_stages(self, _mock):
        stt = _make_mock_stt()
        reasoner = _make_mock_reasoner()
        reasoner.reason.side_effect = RuntimeError("ollama down")

        result = warm_start(stt, reasoner, enable=True)

        self.assertIsNone(result["llm_warm_sec"])
        self.assertIsNone(result["llm_warm_retried"])
        self.assertIn("llm_error", result)
        self.assertIn("ollama down", result["llm_error"])
        self.assertIsInstance(result["stt_cold_sec"], float)
        self.assertIsInstance(result["tts_cache_count"], int)


class TtsCacheIntegrity(unittest.TestCase):
    """Phase 4 통합 전 캐시 누락 차단. 실 fs 검증."""

    def test_cache_count_matches_pre_response_pool(self):
        from tts.engine.pre_response import CACHE_DIR, all_messages

        cache_files = list(CACHE_DIR.glob("*.mp3"))
        expected = len(all_messages())

        self.assertEqual(
            len(cache_files), expected,
            f"TTS cache 개수 불일치: 실제 {len(cache_files)}개 vs 기대 {expected}개. "
            "`python -m tts.engine.generate_cache` 재실행 필요.",
        )


if __name__ == "__main__":
    unittest.main()
