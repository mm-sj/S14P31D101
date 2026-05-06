"""S14P31D101-327 옵션 B 회귀 테스트.

5개 시나리오 + 정규화 + ENV 토글 + fail message 부재 처리.

play_file은 실제 스피커 호출이므로 mock으로 차단. 호출 여부와 인자만 검증.

실행:
    cd embedded
    .venv/bin/python -m unittest tts.test_cache_fallback -v
"""

from __future__ import annotations

import asyncio
import os
import unittest
from pathlib import Path
from unittest import mock

from tts import cache_manifest
from tts.engine import player


CACHE_DIR = cache_manifest.cache_dir()
MANIFEST_TEXT = "집중 모드로 전환할게요!"
NON_MANIFEST_TEXT = "이런 텍스트는 매니페스트에 없어요."
FAIL_TEXT = cache_manifest.FAIL_MESSAGE


def _cache_present() -> bool:
    return cache_manifest.lookup_cached(MANIFEST_TEXT) is not None


@unittest.skipUnless(_cache_present(), "cache_demo 미생성 — `python -m tts.cache_builder` 선행")
class CacheFallbackTests(unittest.TestCase):
    """3-layer 분기 + 정규화 + ENV 토글 검증 (sd.play는 mock)."""

    def setUp(self) -> None:
        # 기본값 환경 (각 테스트가 ENV를 변경할 수 있어 매번 초기화)
        os.environ.pop("TTS_FALLBACK_ENABLED", None)
        os.environ.pop("TTS_FALLBACK_TIMEOUT_S", None)

    # ---------- 정규화 ----------

    def test_normalize_collapses_trailing_punct(self) -> None:
        """느낌표/마침표/공백 변형이 모두 동일 hash로 매핑."""
        h_base = cache_manifest.text_hash("집중 모드로 전환할게요")
        for variant in [
            "집중 모드로 전환할게요!",
            "집중 모드로 전환할게요.",
            "집중 모드로 전환할게요?",
            "집중 모드로 전환할게요  ",
            "  집중 모드로 전환할게요!  ",
            "집중 모드로 전환할게요!!!",
        ]:
            self.assertEqual(
                cache_manifest.text_hash(variant), h_base, msg=f"variant {variant!r}"
            )

    # ---------- 시나리오 1: 정상 + cache hit ----------

    def test_layer1_cache_hit(self) -> None:
        """매니페스트 텍스트 → cache wav 재생 + edge-tts 호출 0회."""
        with mock.patch.object(player, "play_file") as mock_play, \
             mock.patch.object(player, "_synth_with_timeout") as mock_synth:
            player.speak(MANIFEST_TEXT)

        mock_play.assert_called_once()
        played_path: Path = mock_play.call_args.args[0]
        self.assertTrue(played_path.exists())
        self.assertEqual(played_path.parent, CACHE_DIR)
        mock_synth.assert_not_called()

    def test_layer1_cache_hit_via_normalization(self) -> None:
        """LLM 출력 변동(마침표 추가/공백)도 cache hit."""
        with mock.patch.object(player, "play_file") as mock_play, \
             mock.patch.object(player, "_synth_with_timeout") as mock_synth:
            player.speak("집중 모드로 전환할게요.")  # 마침표 변형

        mock_play.assert_called_once()
        mock_synth.assert_not_called()

    # ---------- 시나리오 2: 정상 + cache miss ----------

    def test_layer2_cache_miss_calls_edge_tts(self) -> None:
        """매니페스트 외 텍스트 → edge-tts 호출."""
        async def fake_synth(text, path, timeout):
            path.write_bytes(b"\x00")
            return path

        with mock.patch.object(player, "play_file") as mock_play, \
             mock.patch.object(player, "_synth_with_timeout", side_effect=fake_synth) as mock_synth:
            player.speak(NON_MANIFEST_TEXT)

        mock_synth.assert_called_once()
        mock_play.assert_called_once()

    # ---------- 시나리오 3: 네트워크 차단 + cache hit ----------

    def test_offline_cache_hit_unaffected(self) -> None:
        """edge-tts 강제 실패 모킹해도 cache hit이면 호출 자체가 없음 (offline-safe)."""
        with mock.patch.object(player, "play_file") as mock_play, \
             mock.patch.object(player, "_synth_with_timeout",
                               side_effect=ConnectionError("network down")) as mock_synth:
            player.speak(MANIFEST_TEXT)

        mock_play.assert_called_once()
        mock_synth.assert_not_called()  # cache hit이라 호출 자체 없음

    # ---------- 시나리오 4: 네트워크 차단 + cache miss → fail message ----------

    def test_layer3_timeout_falls_back_to_fail_message(self) -> None:
        """edge-tts timeout → fail message wav 재생."""
        with mock.patch.object(player, "play_file") as mock_play, \
             mock.patch.object(player, "_synth_with_timeout",
                               side_effect=asyncio.TimeoutError()):
            player.speak(NON_MANIFEST_TEXT)

        # play_file이 fail message 경로로 호출
        mock_play.assert_called_once()
        played_path: Path = mock_play.call_args.args[0]
        fail_path = cache_manifest.fail_message_path()
        self.assertEqual(played_path, fail_path)

    def test_layer3_exception_falls_back_to_fail_message(self) -> None:
        """edge-tts 일반 예외(network 등) → fail message wav 재생."""
        with mock.patch.object(player, "play_file") as mock_play, \
             mock.patch.object(player, "_synth_with_timeout",
                               side_effect=ConnectionError("dns")):
            player.speak(NON_MANIFEST_TEXT)

        mock_play.assert_called_once()
        self.assertEqual(mock_play.call_args.args[0], cache_manifest.fail_message_path())

    # ---------- 시나리오 5: ENABLED=false → 기존 경로 회귀 ----------

    def test_disabled_uses_legacy_path(self) -> None:
        """TTS_FALLBACK_ENABLED=0 → cache lookup 무시, _speak_legacy 사용."""
        os.environ["TTS_FALLBACK_ENABLED"] = "0"

        with mock.patch.object(player, "_speak_legacy") as mock_legacy, \
             mock.patch.object(player, "play_file") as mock_play, \
             mock.patch.object(player, "_synth_with_timeout") as mock_synth:
            player.speak(MANIFEST_TEXT)  # 매니페스트 텍스트라도 cache 무시

        mock_legacy.assert_called_once_with(MANIFEST_TEXT)
        mock_play.assert_not_called()
        mock_synth.assert_not_called()

    # ---------- ENV: timeout 외부화 ----------

    def test_timeout_env_override(self) -> None:
        """TTS_FALLBACK_TIMEOUT_S ENV가 _timeout_s에 반영됨."""
        os.environ["TTS_FALLBACK_TIMEOUT_S"] = "5.5"
        self.assertEqual(player._timeout_s(), 5.5)

    def test_timeout_env_invalid_falls_back_to_default(self) -> None:
        """잘못된 값은 default(3.0)로."""
        os.environ["TTS_FALLBACK_TIMEOUT_S"] = "abc"
        self.assertEqual(player._timeout_s(), 3.0)


class FailMessageMissingTests(unittest.TestCase):
    """fail message wav가 미생성된 환경에서 무음 처리 (운영 안전망)."""

    def test_layer3_silent_when_fail_wav_missing(self) -> None:
        """fail_message_path() == None → play_file 미호출, 로그 error."""
        with mock.patch.object(player, "play_file") as mock_play, \
             mock.patch.object(player, "_synth_with_timeout",
                               side_effect=asyncio.TimeoutError()), \
             mock.patch.object(player, "fail_message_path", return_value=None):
            player.speak("이건 어떤 텍스트도 cache에 없음")  # cache miss 강제

        # cache miss + timeout + fail wav 부재 → play_file 미호출
        mock_play.assert_not_called()


if __name__ == "__main__":
    unittest.main()
