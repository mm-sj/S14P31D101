"""LLM 응답 JSON 추출·검증 하네스 (S14P31D101-133).

Ollama `/api/chat`의 `format=json` 경로에서는 bare JSON이 오지만,
갤럭시북/GMS나 format 미지정 호출에서는 마크다운 코드블록, 앞뒤 설명
텍스트, 닫는 괄호 누락 같은 오염이 섞여 올 수 있다. 이 모듈이 그런
혼재 출력에서 JSON을 뽑고 스키마를 검증한다. 실패 시 안전한 fallback
dict를 돌려준다.

BRAIN_PROVIDER 추상화(docs/03 §1)에서 Ollama/갤럭시북/GMS 어느 경로든
동일하게 이 모듈을 통과시키는 게 의도다.
"""

from __future__ import annotations

import json
import re
from typing import Any, Iterable, Optional

VALID_ACTIONS = frozenset({
    "pick_and_place", "push", "mount", "tap",
    "cover", "uncover", "pour", "home", "speak_only",
    "wave_hand", "fold_towel", "mode_switch", "schedule_alert",
})
VALID_ARMS = frozenset({"left", "right", "both", None})
VALID_MODE_DESTINATIONS = frozenset({"focus", "outing", "movie", "game"})
PRIORITY_RANGE = range(1, 6)  # 1~5

# schedule_alert 지연 허용 범위 (초). 5초 ~ 12시간.
SCHEDULE_DELAY_MIN_SEC = 5
SCHEDULE_DELAY_MAX_SEC = 12 * 3600

# target_object가 원래 null이어야 하는 액션. 알 수 없는 ID가 잘못 들어오면 None으로 정규화.
_TARGETLESS_ACTIONS = frozenset({
    "speak_only", "home", "tap", "mode_switch", "wave_hand", "fold_towel",
    "schedule_alert",
})

FALLBACK_RESPONSE: dict[str, Any] = {
    "action": "speak_only",
    "target_object": None,
    "arm": None,
    "destination": None,
    "tts_text": "죄송해요, 그건 제가 할 수 없어요.",
    "priority": 1,
}

_CODE_BLOCK_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)


def extract_json_text(raw: str) -> Optional[str]:
    """LLM 원문에서 JSON 본문 후보 한 덩어리를 뽑아낸다.

    우선순위:
      1. ```json ... ``` / ``` ... ``` 코드블록 (마지막 블록 채택)
      2. 가장 바깥 중괄호 쌍 {...}
      3. '{'만 있고 '}'가 누락된 경우 '}'를 덧붙여 반환 — 파싱은 상위에서
    """
    if not isinstance(raw, str):
        return None
    stripped = raw.strip()
    if not stripped:
        return None

    blocks = _CODE_BLOCK_RE.findall(stripped)
    if blocks:
        return blocks[-1].strip()

    first = stripped.find("{")
    last = stripped.rfind("}")
    if first != -1 and last != -1 and last > first:
        return stripped[first : last + 1]

    if first != -1 and last == -1:
        return stripped[first:] + "}"

    return None


def _try_parse(candidate: str) -> Optional[dict[str, Any]]:
    """JSON 파싱. 실패 시 중괄호 개수 보정을 1회 시도."""
    try:
        obj = json.loads(candidate)
    except json.JSONDecodeError:
        opens = candidate.count("{")
        closes = candidate.count("}")
        patched: Optional[str] = None
        if opens > closes:
            patched = candidate + ("}" * (opens - closes))
        elif closes > opens:
            extra = closes - opens
            trimmed = candidate
            for _ in range(extra):
                idx = trimmed.rfind("}")
                if idx == -1:
                    break
                trimmed = trimmed[:idx] + trimmed[idx + 1 :]
            patched = trimmed
        if patched is None:
            return None
        try:
            obj = json.loads(patched)
        except json.JSONDecodeError:
            return None

    return obj if isinstance(obj, dict) else None


def validate_response_with_status(
    raw: str,
    known_objects: Optional[Iterable[str]] = None,
) -> tuple[dict[str, Any], bool]:
    """LLM 출력 원문을 검증·정규화하고 유효성 플래그를 함께 반환한다 (S14P31D101-134).

    호출자가 `is_valid=False`를 보고 재요청 등 복구 로직을 돌릴 수 있다.
    `validate_response`는 이 함수 위의 호환 wrapper다.

    Args:
        raw: LLM 원문 (마크다운/텍스트 혼재 가능).
        known_objects: 알려진 object_id. 지정 시 target_object가 이 집합에
            없으면 targetless 액션은 None으로 정규화, 그 외는 fallback.

    Returns:
        (정규화된 action dict, is_valid).
        is_valid=False면 반환 dict는 FALLBACK_RESPONSE 복사본.
    """
    candidate = extract_json_text(raw)
    if candidate is None:
        return dict(FALLBACK_RESPONSE), False

    obj = _try_parse(candidate)
    if obj is None:
        return dict(FALLBACK_RESPONSE), False

    action = obj.get("action")
    if action not in VALID_ACTIONS:
        return dict(FALLBACK_RESPONSE), False

    if obj.get("arm") not in VALID_ARMS:
        obj["arm"] = None

    pr = obj.get("priority")
    if not isinstance(pr, int) or pr not in PRIORITY_RANGE:
        obj["priority"] = 1

    if action == "mode_switch":
        if obj.get("destination") not in VALID_MODE_DESTINATIONS:
            return dict(FALLBACK_RESPONSE), False

    if action == "schedule_alert":
        # destination = "초" 정수 문자열 또는 정수
        dest = obj.get("destination")
        delay: Optional[int] = None
        if isinstance(dest, int):
            delay = dest
        elif isinstance(dest, str) and dest.lstrip("-").isdigit():
            delay = int(dest)
        if delay is None or not (SCHEDULE_DELAY_MIN_SEC <= delay <= SCHEDULE_DELAY_MAX_SEC):
            return dict(FALLBACK_RESPONSE), False
        obj["destination"] = str(delay)  # 일관성: 항상 문자열

    if not isinstance(obj.get("tts_text"), str):
        obj["tts_text"] = ""

    obj.setdefault("target_object", None)
    obj.setdefault("destination", None)

    if known_objects is not None and obj.get("target_object") is not None:
        known = set(known_objects)
        if obj["target_object"] not in known:
            if action in _TARGETLESS_ACTIONS:
                obj["target_object"] = None
            else:
                return dict(FALLBACK_RESPONSE), False

    return obj, True


def validate_response(
    raw: str,
    known_objects: Optional[Iterable[str]] = None,
) -> dict[str, Any]:
    """검증·정규화 dict만 반환하는 얇은 호환 wrapper. 실패 시 FALLBACK."""
    obj, _ = validate_response_with_status(raw, known_objects)
    return obj


def validate_response_with_leak_check(
    raw: str,
    known_objects: Optional[Iterable[str]] = None,
    check_language_leak: bool = True,
) -> tuple[dict[str, Any], bool, Optional[list[str]]]:
    """validate_response_with_status 의 확장. tts_text 다국어 누설까지 검사.
    
    기존 호출자는 그대로 validate_response_with_status 사용 가능 (완전 호환).
    누설 검사가 필요한 경우만 이 함수 호출.
    
    Returns:
        (정규화 dict, is_valid, leaked_tokens)
        - leaked_tokens: 누설 발견 시 토큰 리스트, 없으면 None
        - is_valid는 스키마 검증 결과 (누설 발견해도 스키마 OK면 True)
        - 호출자가 leaked_tokens 보고 재요청 여부 결정
    """
    obj, is_valid = validate_response_with_status(raw, known_objects)
    
    if not is_valid or not check_language_leak:
        return obj, is_valid, None
    
    # 스키마 통과 시에만 누설 검사 (lazy import)
    from llm.language_filter import detect_language_leak
    tts = obj.get("tts_text", "")
    leaks = detect_language_leak(tts)
    
    return obj, is_valid, (leaks if leaks else None)
