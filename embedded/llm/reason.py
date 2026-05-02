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

핫픽스 롤백 예시:
    LLM_MODEL=qwen2.5:7b-instruct-q4_K_M python -m main
"""

from __future__ import annotations

import json
import os
from typing import Any, Iterable, Optional

import httpx

from llm.prompt_v1 import SYSTEM_PROMPT_V1
from llm.validation import (
    FALLBACK_RESPONSE,
    VALID_ACTIONS,
    VALID_ARMS,
    VALID_MODE_DESTINATIONS,
    validate_response,
    validate_response_with_status,
)

DEFAULT_HOST = os.getenv("LLM_HOST", "192.168.100.230")
DEFAULT_PORT = 11434
DEFAULT_MODEL = os.getenv("LLM_MODEL", "qwen3:1.7b-q4_K_M")

__all__ = [
    "OllamaReasoner",
    "DEFAULT_HOST",
    "DEFAULT_PORT",
    "DEFAULT_MODEL",
    "FALLBACK_RESPONSE",
    "VALID_ACTIONS",
    "VALID_ARMS",
    "VALID_MODE_DESTINATIONS",
]


class OllamaReasoner:
    def __init__(
        self,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        model: str = DEFAULT_MODEL,
        timeout: float = 60.0,
        system_prompt: str = SYSTEM_PROMPT_V1,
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
        think: Optional[bool] = None,
    ) -> dict[str, Any]:
        """command + context → action dict. command_text=None이면 자율 트리거.

        스키마 검증(validation.validate_response_with_status) 실패 시
        `max_retries` 횟수만큼 동일 payload로 재요청한다 (S14P31D101-134).
        네트워크·HTTP 오류는 재시도하지 않고 즉시 FALLBACK.

        think (S14P31D101-302): None이면 페이로드 미주입(운영 동작). False면 thinking
        비활성(qwen3 같은 thinking-native 모델에서 format=json과 충돌 회피용).
        """
        command = {"source": "stt", "text": command_text} if command_text else None
        user_payload = json.dumps({"context": context, "command": command}, ensure_ascii=False)

        payload = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": self._system_prompt},
                {"role": "user", "content": user_payload},
            ],
            "stream": False,
            "format": "json",
            "options": {"temperature": 0.1, "num_predict": 100},
            "keep_alive": "5m",  # S14P31D101-315: KEEP_ALIVE=0 cold load(2.4s/호출) 회피. 시연 5분 이내 warm 유지.
        }
        if think is not None:
            payload["think"] = think

        last_obj: dict[str, Any] = dict(FALLBACK_RESPONSE)
        attempts = max_retries + 1
        for attempt in range(1, attempts + 1):
            try:
                with httpx.Client(timeout=self._timeout) as client:
                    resp = client.post(self._url, json=payload)
                    resp.raise_for_status()
                    content = resp.json()["message"]["content"]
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
                "options": {"temperature": 0.1, "num_predict": 100},
            }

            try:
                with httpx.Client(timeout=self._timeout) as client:
                    resp = client.post(self._url, json=payload)
                    resp.raise_for_status()
                    content = resp.json()["message"]["content"]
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
