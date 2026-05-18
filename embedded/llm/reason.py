"""LLM 추론 래퍼 — 132 프롬프트 v1 기반 Ollama /api/chat 직접 호출.

2호기 Ollama 서버를 대상으로 한다 (default: 192.168.100.230:11434). 139에서는
모드 판별기 Tier 2/3 경로에서만 호출된다 (Tier 1은 이 래퍼를 타지 않고 즉시
ModeState만 업데이트).

응답 검증은 `llm.validation.validate_response`(133)에 위임한다. 네트워크/HTTP
오류나 스키마 실패 시 모두 speak_only fallback을 돌려주어 coordinator가 안전히
이어갈 수 있게 한다.

환경변수 (S14P31D101-306):
- LLM_HOST:  ollama 서버 호스트 (default: 192.168.100.230)
- LLM_MODEL: ollama 모델 식별자 (default: qwen3:1.7b-q4_K_M)

환경변수 (S14P31D101-319 / 323):
- LLM_HALLUCINATION_FALLBACK: STT 환각 패턴 차단 토글 (default: 1)
    - 1 → 환각 패턴 매칭 시 LLM 호출 우회 + speak_only fallback
    - 0 → 환각 패턴 무시, 기존 LLM 호출 흐름 (시연 회귀 통로)

핫픽스 롤백 예시:
    LLM_MODEL=qwen2.5:7b-instruct-q4_K_M python -m main
"""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Callable, Iterable, Optional

import httpx

from llm.prompt_v4 import SYSTEM_PROMPT_V4
from llm.validation import (
    FALLBACK_RESPONSE,
    VALID_ACTIONS,
    VALID_ARMS,
    VALID_MODE_DESTINATIONS,
    validate_response,
    validate_response_with_status,
)

logger = logging.getLogger("llm.reason")

DEFAULT_HOST = os.getenv("LLM_HOST", "192.168.100.230")
DEFAULT_PORT = 11434
DEFAULT_MODEL = os.getenv("LLM_MODEL", "qwen3:1.7b-q4_K_M")


def _coerce_keep_alive(v: Any) -> Any:
    """ollama는 duration 문자열('5m','30s') 또는 정수 초만 허용. 문자열 '-1'/'0'은 정수로 변환."""
    if isinstance(v, str) and v.lstrip("-").isdigit():
        return int(v)
    return v


# S14P31D101-317: streaming 응답에서 tts_text 필드가 완성되는 즉시 TTS 조기 시작용.
# 닫는 따옴표 도달 = JSON escape 고려 정규식 매칭 성공.
_TTS_TEXT_RE = re.compile(r'"tts_text"\s*:\s*"((?:\\.|[^"\\])*)"')


def try_extract_tts_text(content: str) -> Optional[str]:
    """누적 streaming content 에서 tts_text 값이 완성됐으면 unescape 해서 반환.

    완성되지 않았거나 (닫는 따옴표 미도달) JSON 디코드 실패 시 None.
    bench_interactive 의 _try_extract_tts_text 와 동일 동작 (S14P31D101-317).
    """
    m = _TTS_TEXT_RE.search(content)
    if not m:
        return None
    try:
        return json.loads(f'"{m.group(1)}"')
    except json.JSONDecodeError:
        return None

# S14P31D101-319/323: STT 환각 패턴. 314 Phase 2A/2B + 324 Phase 5 outlier 관찰.
# 정확 일치 매칭만 사용 (부분 일치는 정상 명령 false positive 위험. e.g. "고맙다는 말 전해줘")
HALLUCINATION_PATTERNS: frozenset[str] = frozenset({
    "고맙습니다",          # 314 Phase 2A edge_quiet (조용한 발화 환각)
    "수고하셨습니다",       # 314 Phase 2B edge_quiet
    "고 수고하셨습니다",    # 314 Phase 2B edge_quiet 변형
    "감사합니다",          # 일반적 한국어 Whisper 환각 (예방적)
    "수건 폰 책",         # 324 Phase 5 A trial 2 (hotwords amalgam)
    "자비스",             # 324 Phase 5 C trial 3 (wake 키워드 자체 캡처)
})

# 환각 매칭 시 즉시 반환할 응답. FALLBACK_RESPONSE 와 같은 스키마, tts_text 만 다름.
HALLUCINATION_FALLBACK_RESPONSE: dict[str, Any] = {
    "action": "speak_only",
    "target_object": None,
    "arm": None,
    "destination": None,
    "tts_text": "잘 못 들었어요. 다시 말씀해주세요.",
    "priority": 1,
}

__all__ = [
    "OllamaReasoner",
    "DEFAULT_HOST",
    "DEFAULT_PORT",
    "DEFAULT_MODEL",
    "FALLBACK_RESPONSE",
    "HALLUCINATION_PATTERNS",
    "HALLUCINATION_FALLBACK_RESPONSE",
    "is_hallucination",
    "try_extract_tts_text",
    "VALID_ACTIONS",
    "VALID_ARMS",
    "VALID_MODE_DESTINATIONS",
]


def is_hallucination(text: Optional[str]) -> bool:
    """STT 환각 패턴 매칭 (S14P31D101-319/323).

    - text=None / 공백만 → False (None 은 자율 트리거 의도, 공백은 coordinator 에서 이미 차단)
    - text.strip() 후 정확 일치만 검사 (부분 일치는 정상 명령 false positive 위험)
    """
    if not text:
        return False
    stripped = text.strip()
    if not stripped:
        return False
    return stripped in HALLUCINATION_PATTERNS


class OllamaReasoner:
    def __init__(
        self,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        model: str = DEFAULT_MODEL,
        timeout: float = 60.0,
        system_prompt: str = SYSTEM_PROMPT_V4,
    ) -> None:
        self._url = f"http://{host}:{port}/api/chat"
        self._model = model
        self._timeout = timeout
        self._system_prompt = system_prompt

    def reason(
        self,
        command_text: Optional[str],
        context: dict[str, Any],
        known_objects: Optional[Iterable[str]] = None,
        max_retries: int = 1,
        think: bool = False,
        on_tts_text: Optional[Callable[[str], None]] = None,
    ) -> dict[str, Any]:
        """command + context → action dict. command_text=None이면 자율 트리거.

        스키마 검증(validation.validate_response_with_status) 실패 시
        `max_retries` 횟수만큼 동일 payload로 재요청한다 (S14P31D101-134).
        네트워크·HTTP 오류는 재시도하지 않고 즉시 FALLBACK.

        think (S14P31D101-302/319): qwen3 thinking 활성 여부.
            - False (default) → API 에 `think:false` 명시. qwen3 thinking-native 모델에서
              num_predict 가 thinking 에 우선 소모되어 message.content 가 빈 문자열로
              잘리는 raw='' retry 패턴 회피 (319 Phase 1-2 정량 검증, 5/5 PASS).
            - True → 디버깅/검증 용도. 운영 진입 금지.
        S14P31D101-319: 기존 Optional[bool]=None 기본값에서 bool=False 로 변경. 호출자
        누락 시 raw='' retry 패턴 자동 회피 (Phase 1-2 발견 메모 §6.5).

        S14P31D101-319/323: command_text 가 STT 환각 패턴 (HALLUCINATION_PATTERNS) 일
        경우 LLM 호출을 우회하고 즉시 speak_only fallback 반환.
        ENV `LLM_HALLUCINATION_FALLBACK=0` 으로 비활성화 가능 (시연 회귀 통로).
        """
        # S14P31D101-319/323: STT 환각 차단. LLM 호출 자체를 우회 → 시연 6~7s 어색한 응답 회피.
        if os.environ.get("LLM_HALLUCINATION_FALLBACK", "1") != "0":
            if is_hallucination(command_text):
                logger.info(
                    f"[hallucination_blocked] STT 환각 패턴 차단: text={command_text!r} "
                    "→ LLM 호출 우회, speak_only fallback 반환"
                )
                return dict(HALLUCINATION_FALLBACK_RESPONSE)

        command = {"source": "stt", "text": command_text} if command_text else None
        user_payload = json.dumps({"context": context, "command": command}, ensure_ascii=False)

        # S14P31D101-317: on_tts_text 콜백 있으면 스트리밍 분기 (TTS 조기 시작용).
        # length_retry 와의 충돌 회피를 위해 처음부터 num_predict=200 으로 시작
        # → done_reason="length" + np<200 조건 자체가 발생하지 않음 → 잘린 tts_text 재생 위험 제거.
        if on_tts_text is not None:
            return self._reason_streaming(
                user_payload=user_payload,
                known_objects=known_objects,
                think=think,
                on_tts_text=on_tts_text,
            )

        payload = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": self._system_prompt},
                {"role": "user", "content": user_payload},
            ],
            "stream": False,
            "format": "json",
            "options": {
                "temperature": 0.1,
                "num_predict": 60,
                "num_ctx": int(os.getenv("LLM_NUM_CTX", "8192")),
            },
            "keep_alive": _coerce_keep_alive(os.getenv("LLM_KEEP_ALIVE", "-1")),
            "think": think,
        }

        last_obj: dict[str, Any] = dict(FALLBACK_RESPONSE)
        attempts = max_retries + 1
        for attempt in range(1, attempts + 1):
            try:
                with httpx.Client(timeout=self._timeout) as client:
                    resp = client.post(self._url, json=payload)
                    resp.raise_for_status()
                    data = resp.json()
                    # length 잘림 → np 늘려 1회 재시도
                    if data.get("done_reason") == "length" and payload["options"]["num_predict"] < 200:
                        logger.info(f"[length_retry] np={payload['options']['num_predict']} 잘림 → np=200 재호출")
                        payload["options"]["num_predict"] = 200
                        resp = client.post(self._url, json=payload)
                        resp.raise_for_status()
                        data = resp.json()
                    content = data["message"]["content"]
            except Exception as e:
                print(f"[llm.reason] Ollama 호출 실패 (attempt {attempt}/{attempts}): {e}")
                return dict(FALLBACK_RESPONSE)

            obj, is_valid = validate_response_with_status(content, known_objects=known_objects)
            if is_valid:
                return obj
            last_obj = obj
            if attempt < attempts:
                print(f"[llm.reason] 스키마 검증 실패, 재요청 (attempt {attempt}/{attempts}) | raw={content!r}")

        print(f"[llm.reason] 재요청 소진, FALLBACK 반환")
        return last_obj

    def _reason_streaming(
        self,
        user_payload: str,
        known_objects: Optional[Iterable[str]],
        think: bool,
        on_tts_text: Callable[[str], None],
    ) -> dict[str, Any]:
        """스트리밍 응답 + tts_text 완성 즉시 콜백 1회 호출 (S14P31D101-317).

        설계 메모:
        - num_predict=200 고정 → length_retry 트리거 조건 회피.
          (기존 reason() 의 length_retry 는 np<200 일 때만 발동)
        - 콜백은 최대 1회만 호출. 호출자(Coordinator)는 이 시점 이후 자체 _speak()
          호출을 스킵하여 이중 재생을 피해야 한다.
        - 콜백 예외는 무시 (TTS 시작 실패가 LLM 흐름을 막지 않도록).
        - 스트림이 tts_text 완성 전에 끊기면 콜백 미발화 → 호출자는 평소처럼
          전체 응답으로 _speak() 진행 (안전한 fallback).
        """
        payload = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": self._system_prompt},
                {"role": "user", "content": user_payload},
            ],
            "stream": True,
            "format": "json",
            "options": {
                "temperature": 0.1,
                "num_predict": 200,
                "num_ctx": int(os.getenv("LLM_NUM_CTX", "8192")),
            },
            "keep_alive": _coerce_keep_alive(os.getenv("LLM_KEEP_ALIVE", "-1")),
            "think": think,
        }

        content = ""
        fired = False
        try:
            with httpx.Client(timeout=self._timeout) as client:
                with client.stream("POST", self._url, json=payload) as resp:
                    resp.raise_for_status()
                    for line in resp.iter_lines():
                        if not line:
                            continue
                        try:
                            chunk = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        delta = chunk.get("message", {}).get("content", "")
                        if delta:
                            content += delta
                            if not fired:
                                extracted = try_extract_tts_text(content)
                                if extracted:
                                    fired = True
                                    try:
                                        on_tts_text(extracted)
                                    except Exception as e:
                                        logger.warning(f"[stream-tts] 콜백 예외: {e}")
                        if chunk.get("done"):
                            break
        except Exception as e:
            print(f"[llm.reason] 스트리밍 호출 실패: {e}")
            return dict(FALLBACK_RESPONSE)

        obj, is_valid = validate_response_with_status(content, known_objects=known_objects)
        if is_valid:
            return obj
        print(f"[llm.reason] 스트리밍 스키마 검증 실패 | raw={content!r}")
        return obj

    def reason_with_hint(
        self,
        command_text: Optional[str],
        context: dict[str, Any],
        known_objects: Optional[Iterable[str]] = None,
        max_retries: int = 1,
        check_language_leak: bool = True,
    ) -> dict[str, Any]:
        """reason()의 확장. 누설 검출 + 재시도 시 동적 힌트 주입.

        S14P31D101-134 후속. 기존 reason()은 그대로 유지.

        - check_language_leak=True면 스키마 통과 후 tts_text 누설 검사
          누설 발견 시 재시도 (스키마 실패와 동일하게 처리)
        - 재시도 시 system_prompt 끝에 실패 사유 힌트 추가
        """
        from llm.validation import validate_response_with_leak_check

        command = {"source": "stt", "text": command_text} if command_text else None
        user_payload = json.dumps(
            {"context": context, "command": command}, ensure_ascii=False
        )

        last_obj: dict[str, Any] = dict(FALLBACK_RESPONSE)
        attempts = max_retries + 1
        current_system = self._system_prompt

        for attempt in range(1, attempts + 1):
            payload = {
                "model": self._model,
                "messages": [
                    {"role": "system", "content": current_system},
                    {"role": "user", "content": user_payload},
                ],
                "stream": False,
                "format": "json",
                "options": {
                    "temperature": 0.1,
                    "num_predict": 60,
                    "num_ctx": int(os.getenv("LLM_NUM_CTX", "8192")),
                },
                "keep_alive": _coerce_keep_alive(os.getenv("LLM_KEEP_ALIVE", "-1")),
            }

            try:
                with httpx.Client(timeout=self._timeout) as client:
                    resp = client.post(self._url, json=payload)
                    resp.raise_for_status()
                    data = resp.json()
                    if data.get("done_reason") == "length" and payload["options"]["num_predict"] < 200:
                        logger.info(f"[length_retry] np={payload['options']['num_predict']} 잘림 → np=200 재호출")
                        payload["options"]["num_predict"] = 200
                        resp = client.post(self._url, json=payload)
                        resp.raise_for_status()
                        data = resp.json()
                    content = data["message"]["content"]
            except Exception as e:
                print(f"[llm.reason_with_hint] 호출 실패 (attempt {attempt}/{attempts}): {e}")
                return dict(FALLBACK_RESPONSE)

            obj, is_valid, leaks = validate_response_with_leak_check(
                content, known_objects=known_objects,
                check_language_leak=check_language_leak,
            )

            if is_valid and not leaks:
                return obj

            last_obj = obj

            # 재시도 시 힌트 주입
            if attempt < attempts:
                if not is_valid:
                    hint = "\n\n[재시도 안내] 이전 응답이 스키마 검증에 실패했습니다. 정확한 JSON 형식과 enum 값을 사용해주세요."
                elif leaks:
                    hint = f"\n\n[재시도 안내] 이전 응답의 tts_text에 한국어가 아닌 문자가 포함되었습니다 (예: {leaks[:3]}). 순한국어로 다시 답해주세요."
                else:
                    hint = ""
                current_system = self._system_prompt + hint

                reason_str = "스키마 실패" if not is_valid else f"누설({leaks[:3]})"
                print(f"[llm.reason_with_hint] {reason_str}, 재요청 (attempt {attempt}/{attempts}) | raw={content!r}")

        print(f"[llm.reason_with_hint] 재요청 소진, FALLBACK 반환")
        return last_obj 
