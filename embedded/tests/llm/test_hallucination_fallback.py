"""STT 환각 fallback 단위 테스트 (S14P31D101-319/323).

Phase 2 구현물 (`llm.reason.is_hallucination` + `OllamaReasoner.reason`
진입부 분기) 검증. 핵심 보장:
  - 환각 6종 → LLM 호출 0건 + speak_only 응답
  - 정상 명령 7종 → LLM 호출 1건 + 검증 통과
  - ENV `LLM_HALLUCINATION_FALLBACK=0` → 환각도 LLM 호출 (회귀 통로)
  - 변형 입력 (앞뒤 공백, 부분 일치 false positive 회피)

mock 전략: httpx.Client 를 monkeypatch 하여 호출 카운트 + payload 캡처.
실제 Ollama 도달 없이 결정적 검증.

실행:
    cd /home/gunho/S14P31D101/embedded
    PYTHONPATH=. .venv/bin/python -m unittest tests.llm.test_hallucination_fallback -v
"""

from __future__ import annotations

import json
import os
import unittest
from unittest.mock import patch

from llm.reason import (
    HALLUCINATION_FALLBACK_RESPONSE,
    HALLUCINATION_PATTERNS,
    OllamaReasoner,
    is_hallucination,
)
from llm.validation import FALLBACK_RESPONSE


# 정상 명령 7종 — 314 §10.2 안정 명령 + 운영 핵심 발화
NORMAL_COMMANDS = (
    "컵 치워줘",
    "수건 접어줘",
    "물 따라줘",
    "집중 모드",
    "안녕",
    "졸리니까 두드려줘",
    "모니터 옮겨줘",
)

# 환각 6종 — HALLUCINATION_PATTERNS 와 동일. 별도 리터럴로 두어 회귀 시 차이 노출.
HALLUCINATION_INPUTS = (
    "고맙습니다",
    "수고하셨습니다",
    "고 수고하셨습니다",
    "감사합니다",
    "수건 폰 책",
    "자비스",
)


class _MockResponse:
    """httpx.Response 의 최소 인터페이스 (raise_for_status / json)."""

    def __init__(self, payload: dict) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self._payload


class _MockClient:
    """httpx.Client context manager 대체. post() 호출을 카운트."""

    call_count = 0
    last_payloads: list[dict] = []

    def __init__(self, *args, **kwargs) -> None:
        pass

    def __enter__(self) -> "_MockClient":
        return self

    def __exit__(self, *args) -> None:
        return None

    def post(self, url: str, json: dict | None = None) -> _MockResponse:
        type(self).call_count += 1
        type(self).last_payloads.append(json or {})
        # 정상 path 시뮬: 항상 검증 통과하는 speak_only 응답
        return _MockResponse({
            "message": {
                "content": '{"action":"speak_only","target_object":null,"arm":null,'
                           '"destination":null,"tts_text":"네, 알겠어요!","priority":1}',
                "thinking": None,
            },
            "done_reason": "stop",
            "eval_count": 41,
            "prompt_eval_count": 2890,
            "total_duration": 2_300_000_000,
        })

    @classmethod
    def reset(cls) -> None:
        cls.call_count = 0
        cls.last_payloads = []


class IsHallucinationFn(unittest.TestCase):
    """순수 함수 단위 검증."""

    def test_all_six_patterns_match(self):
        for p in HALLUCINATION_INPUTS:
            with self.subTest(pattern=p):
                self.assertTrue(is_hallucination(p), f"환각 미차단: {p!r}")

    def test_pattern_set_locked(self):
        # 환각 패턴 6종 = 명세 고정 (회귀 시 추가/삭제 명시적 변경 강제)
        self.assertEqual(set(HALLUCINATION_INPUTS), set(HALLUCINATION_PATTERNS))

    def test_normal_commands_pass(self):
        for c in NORMAL_COMMANDS:
            with self.subTest(command=c):
                self.assertFalse(is_hallucination(c), f"정상 false positive: {c!r}")

    def test_partial_overlap_not_blocked(self):
        # "고맙다는 말 전해줘" 같은 정상 명령에 환각 패턴이 부분 포함되어도 통과
        partial_overlap_normals = (
            "고맙다는 말 전해줘",
            "감사 카드 써줘",
            "수고 메시지 전달",
            "자비스야 고마워",  # "자비스" 포함하지만 정확 일치 아님
        )
        for c in partial_overlap_normals:
            with self.subTest(command=c):
                self.assertFalse(is_hallucination(c), f"부분 일치 false positive: {c!r}")

    def test_whitespace_stripped(self):
        # 앞뒤 공백 있어도 정확 일치로 간주
        for p in HALLUCINATION_INPUTS:
            with self.subTest(pattern=p):
                self.assertTrue(is_hallucination(f"  {p}  "), f"공백 stripped 미작동: {p!r}")
                self.assertTrue(is_hallucination(f"\t{p}\n"), f"탭/개행 stripped 미작동: {p!r}")

    def test_empty_and_none(self):
        # 빈 문자열/공백/None 은 환각 매칭 X (자율 트리거 또는 coordinator 차단 의도)
        self.assertFalse(is_hallucination(""))
        self.assertFalse(is_hallucination("   "))
        self.assertFalse(is_hallucination("\n\t"))
        self.assertFalse(is_hallucination(None))


class ReasonHallucinationBlocked(unittest.TestCase):
    """OllamaReasoner.reason() 진입부 환각 차단 검증.

    mock httpx.Client 로 LLM 호출 카운트. 환각 매칭 시 호출 0건 보장.
    """

    def setUp(self) -> None:
        _MockClient.reset()
        # ENV 기본 동작 (활성화) 보장
        self._env_backup = os.environ.pop("LLM_HALLUCINATION_FALLBACK", None)
        self._patcher = patch("llm.reason.httpx.Client", _MockClient)
        self._patcher.start()
        self._reasoner = OllamaReasoner()

    def tearDown(self) -> None:
        self._patcher.stop()
        if self._env_backup is not None:
            os.environ["LLM_HALLUCINATION_FALLBACK"] = self._env_backup
        else:
            os.environ.pop("LLM_HALLUCINATION_FALLBACK", None)

    def test_hallucination_blocks_llm_call(self):
        for text in HALLUCINATION_INPUTS:
            with self.subTest(text=text):
                _MockClient.reset()
                resp = self._reasoner.reason(text, context={"objects": [], "mode": "office"})
                self.assertEqual(_MockClient.call_count, 0,
                                 f"환각 입력에 LLM 호출 발생: {text!r}")
                self.assertEqual(resp, HALLUCINATION_FALLBACK_RESPONSE)
                # FALLBACK_RESPONSE("잠시 문제가 생겼어요.") 와 다른 메시지여야 운영 디버깅 분리 가능
                self.assertNotEqual(resp["tts_text"], FALLBACK_RESPONSE["tts_text"])
                self.assertEqual(resp["action"], "speak_only")

    def test_hallucination_with_whitespace_blocks(self):
        _MockClient.reset()
        resp = self._reasoner.reason("  고맙습니다  ", context={"objects": [], "mode": "office"})
        self.assertEqual(_MockClient.call_count, 0)
        self.assertEqual(resp, HALLUCINATION_FALLBACK_RESPONSE)

    def test_normal_command_invokes_llm(self):
        for text in NORMAL_COMMANDS:
            with self.subTest(text=text):
                _MockClient.reset()
                resp = self._reasoner.reason(text, context={"objects": [], "mode": "office"})
                self.assertEqual(_MockClient.call_count, 1,
                                 f"정상 명령이 LLM 호출 안 함: {text!r}")
                # mock 응답이 검증 통과 → speak_only 정답
                self.assertEqual(resp["action"], "speak_only")
                self.assertEqual(resp["tts_text"], "네, 알겠어요!")

    def test_none_text_invokes_llm(self):
        # command_text=None → 자율 트리거 의도. 환각 차단 X.
        _MockClient.reset()
        self._reasoner.reason(None, context={"objects": [], "mode": "office"})
        self.assertEqual(_MockClient.call_count, 1)


class ReasonHallucinationToggle(unittest.TestCase):
    """ENV 토글 회귀 통로 검증."""

    def setUp(self) -> None:
        _MockClient.reset()
        self._env_backup = os.environ.pop("LLM_HALLUCINATION_FALLBACK", None)
        self._patcher = patch("llm.reason.httpx.Client", _MockClient)
        self._patcher.start()
        self._reasoner = OllamaReasoner()

    def tearDown(self) -> None:
        self._patcher.stop()
        if self._env_backup is not None:
            os.environ["LLM_HALLUCINATION_FALLBACK"] = self._env_backup
        else:
            os.environ.pop("LLM_HALLUCINATION_FALLBACK", None)

    def test_toggle_off_invokes_llm_for_hallucination(self):
        os.environ["LLM_HALLUCINATION_FALLBACK"] = "0"
        _MockClient.reset()
        resp = self._reasoner.reason("고맙습니다", context={"objects": [], "mode": "office"})
        self.assertEqual(_MockClient.call_count, 1, "토글 off 시 LLM 호출 안 함")
        # mock 응답이 검증 통과
        self.assertEqual(resp["action"], "speak_only")

    def test_toggle_default_blocks(self):
        # default = 활성화 → 환각 차단
        _MockClient.reset()
        resp = self._reasoner.reason("자비스", context={"objects": [], "mode": "office"})
        self.assertEqual(_MockClient.call_count, 0)
        self.assertEqual(resp, HALLUCINATION_FALLBACK_RESPONSE)

    def test_toggle_explicit_one_blocks(self):
        os.environ["LLM_HALLUCINATION_FALLBACK"] = "1"
        _MockClient.reset()
        resp = self._reasoner.reason("자비스", context={"objects": [], "mode": "office"})
        self.assertEqual(_MockClient.call_count, 0)
        self.assertEqual(resp, HALLUCINATION_FALLBACK_RESPONSE)


class ReasonThinkDefault(unittest.TestCase):
    """think 기본값 False 안전성 검증 (319 발견 메모 §6.5).

    호출자가 think 인자를 누락해도 raw='' retry 패턴 회피 보장.
    """

    def setUp(self) -> None:
        _MockClient.reset()
        os.environ["LLM_HALLUCINATION_FALLBACK"] = "0"  # 환각 분기 비활성화하여 LLM payload 검증
        self._patcher = patch("llm.reason.httpx.Client", _MockClient)
        self._patcher.start()
        self._reasoner = OllamaReasoner()

    def tearDown(self) -> None:
        self._patcher.stop()
        os.environ.pop("LLM_HALLUCINATION_FALLBACK", None)

    def test_think_default_false_in_payload(self):
        _MockClient.reset()
        # think 인자 누락 → 기본값 False 가 payload 에 명시되어야 함
        self._reasoner.reason("안녕", context={"objects": [], "mode": "office"})
        self.assertEqual(_MockClient.call_count, 1)
        payload = _MockClient.last_payloads[0]
        self.assertIn("think", payload)
        self.assertEqual(payload["think"], False, "think 누락 시 False 자동 명시 안 됨")

    def test_think_explicit_false(self):
        _MockClient.reset()
        self._reasoner.reason("안녕", context={"objects": [], "mode": "office"}, think=False)
        payload = _MockClient.last_payloads[0]
        self.assertEqual(payload["think"], False)

    def test_think_explicit_true(self):
        _MockClient.reset()
        self._reasoner.reason("안녕", context={"objects": [], "mode": "office"}, think=True)
        payload = _MockClient.last_payloads[0]
        self.assertEqual(payload["think"], True)


if __name__ == "__main__":
    unittest.main()
