"""LLM 추론 래퍼 — 132 프롬프트 v1 기반 Ollama /api/chat 직접 호출.

2호기 Ollama 서버(192.168.10.2:11434)를 대상으로 한다. 139에서는 모드 판별기
Tier 2/3 경로에서만 호출된다 (Tier 1은 이 래퍼를 타지 않고 즉시 ModeState만
업데이트).

실패 시 speak_only fallback을 돌려주어 coordinator가 안전하게 이어갈 수 있게 한다.
"""

from __future__ import annotations

import json
from typing import Any, Optional

import httpx

from llm.prompt_v1 import SYSTEM_PROMPT_V1

DEFAULT_HOST = "192.168.10.2"
DEFAULT_PORT = 11434
DEFAULT_MODEL = "qwen2.5:7b-instruct-q4_K_M"

VALID_ACTIONS = frozenset({
    "pick_and_place", "push", "mount", "tap",
    "cover", "uncover", "pour", "home", "speak_only",
    "wave_hand", "fold_towel", "mode_switch",
})
VALID_ARMS = frozenset({"left", "right", "both", None})
VALID_MODE_DESTINATIONS = frozenset({"focus", "outing", "movie", "game"})

FALLBACK_RESPONSE: dict[str, Any] = {
    "action": "speak_only",
    "target_object": None,
    "arm": None,
    "destination": None,
    "tts_text": "잠시 문제가 생겼어요.",
    "priority": 1,
}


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
    ) -> dict[str, Any]:
        """command + context → action dict. command_text=None이면 자율 트리거."""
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
        }

        try:
            with httpx.Client(timeout=self._timeout) as client:
                resp = client.post(self._url, json=payload)
                resp.raise_for_status()
                content = resp.json()["message"]["content"]
        except Exception as e:
            print(f"[llm.reason] Ollama 호출 실패: {e}")
            return dict(FALLBACK_RESPONSE)

        return self._parse_and_validate(content)

    @staticmethod
    def _parse_and_validate(raw: str) -> dict[str, Any]:
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError as e:
            print(f"[llm.reason] JSON 파싱 실패: {e} | raw={raw!r}")
            return dict(FALLBACK_RESPONSE)

        if not isinstance(obj, dict):
            print(f"[llm.reason] JSON이 dict가 아님: {type(obj).__name__}")
            return dict(FALLBACK_RESPONSE)

        action = obj.get("action")
        if action not in VALID_ACTIONS:
            print(f"[llm.reason] invalid action: {action!r}")
            return dict(FALLBACK_RESPONSE)

        if obj.get("arm") not in VALID_ARMS:
            obj["arm"] = None

        pr = obj.get("priority")
        if not isinstance(pr, int) or pr < 1 or pr > 5:
            obj["priority"] = 1

        if action == "mode_switch":
            dest = obj.get("destination")
            if dest not in VALID_MODE_DESTINATIONS:
                print(f"[llm.reason] mode_switch with invalid destination: {dest!r}")
                return dict(FALLBACK_RESPONSE)

        if not isinstance(obj.get("tts_text"), str):
            obj["tts_text"] = ""

        obj.setdefault("target_object", None)
        obj.setdefault("destination", None)

        return obj
