"""선응답 메시지 풀 — 카테고리별 랜덤 선택 + 캐시 로드."""

from __future__ import annotations

import hashlib
import random
from pathlib import Path

CACHE_DIR = Path(__file__).parent / "cache"

PRE_RESPONSES: dict[str, list[str]] = {
    "default": [
        "알겠어요, 확인 중이에요.",
        "잠시만요, 생각 중이에요.",
        "네, 바로 확인할게요.",
        "잠깐만요, 판단하고 있어요.",
        "알겠습니다, 처리 중이에요.",
    ],
    "greeting": [
        "네, 말씀하세요!",
        "안녕하세요! 잠시만요.",
    ],
    "action": [
        "알겠어요, 어떻게 할지 생각 중이에요.",
        "네, 준비할게요. 잠시만요.",
        "확인했어요, 바로 처리할게요.",
    ],
}


def pick_pre_response(category: str = "default") -> str:
    """카테고리에서 랜덤 선응답 메시지 선택."""
    messages = PRE_RESPONSES.get(category, PRE_RESPONSES["default"])
    return random.choice(messages)


def all_messages() -> list[tuple[str, str]]:
    """모든 (카테고리, 메시지) 쌍 반환. 캐시 생성용."""
    result = []
    for category, messages in PRE_RESPONSES.items():
        for msg in messages:
            result.append((category, msg))
    return result


def _cache_key(category: str, text: str) -> str:
    h = hashlib.md5(text.encode()).hexdigest()[:8]
    return f"{category}_{h}"


def pick_pre_response_cached(category: str = "default") -> tuple[str, Path | None]:
    """캐시된 선응답 (텍스트, mp3 경로) 반환. 캐시 없으면 path=None."""
    text = pick_pre_response(category)
    key = _cache_key(category, text)
    cached = CACHE_DIR / f"{key}.mp3"
    return text, cached if cached.exists() else None


def pick_pre_response_deterministic(category: str = "default", index: int = 0) -> tuple[str, Path | None]:
    """S14P31D101-324: 시연 일관성용. 카테고리의 index 번째 메시지 고정 반환."""
    messages = PRE_RESPONSES.get(category, PRE_RESPONSES["default"])
    text = messages[index % len(messages)]
    key = _cache_key(category, text)
    cached = CACHE_DIR / f"{key}.mp3"
    return text, cached if cached.exists() else None
