"""Phase 3-B' 실험용: manipulation tools의 required 필드 축소 버전.

Phase 3-B에서 manipulation 카테고리가 1/13 (7.7%), 실패 12건 중 11건이
no_tool_call로 나왔다. 가설:
    "Gemma 4 E4B가 5 required fields를 동시에 채우는 것을 어려워한다."

본 파일은 tools_schema.py의 manipulation 6개 function을 복제하되 다음을 바꾼다:
    - required: [target_object, tts_text, priority] 3개만 (arm, destination 제외)
    - arm / destination은 properties에는 남기되 optional
    - description은 1줄로 축약 (Phase 3-A에서 긴 description이 hallucination을
      유발한 정황이 있었음)

실험 범위는 manipulation 6종으로 한정. gesture / speak / mode_switch는
Phase 3-B에서 이미 제약 조건이 다르고 성공률도 달랐으므로 본 실험 범위 밖.

실행:
    from llm.tools_schema_minimal import MANIPULATION_TOOLS_MINIMAL
    # run_phase3b_prime.py 참조
"""
from __future__ import annotations

from llm.tools_schema import (
    _ARM_FIELD,
    _DESTINATION_FREE_FIELD,
    _PRIORITY_FIELD,
    _TARGET_OBJECT_FIELD,
    _TTS_FIELD,
)

# Phase 3-B'에서는 required만 줄인다. 3개: target_object, tts_text, priority.
_MIN_REQUIRED = ["target_object", "tts_text", "priority"]


MANIPULATION_TOOLS_MINIMAL = [
    {
        "type": "function",
        "function": {
            "name": "pick_and_place",
            "description": "물체를 집어서 이동. 예: '컵 치워줘', '펜 정리해줘', '모니터 옮겨줘'.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_object": _TARGET_OBJECT_FIELD,
                    "arm": _ARM_FIELD,                         # optional
                    "destination": _DESTINATION_FREE_FIELD,    # optional
                    "tts_text": _TTS_FIELD,
                    "priority": _PRIORITY_FIELD,
                },
                "required": _MIN_REQUIRED,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "push",
            "description": "물체를 밀어서 이동. 예: '물병 이쪽으로 밀어줘', '물 줘'.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_object": _TARGET_OBJECT_FIELD,
                    "arm": _ARM_FIELD,
                    "destination": _DESTINATION_FREE_FIELD,
                    "tts_text": _TTS_FIELD,
                    "priority": _PRIORITY_FIELD,
                },
                "required": _MIN_REQUIRED,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "mount",
            "description": "거치대에 부착. 예: '핸드폰 충전해줘', '폰 거치대에 올려줘'.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_object": _TARGET_OBJECT_FIELD,
                    "arm": _ARM_FIELD,
                    "destination": _DESTINATION_FREE_FIELD,
                    "tts_text": _TTS_FIELD,
                    "priority": _PRIORITY_FIELD,
                },
                "required": _MIN_REQUIRED,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cover",
            "description": "수건/천으로 덮기. 예: '키보드 덮어줘'.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_object": _TARGET_OBJECT_FIELD,
                    "arm": _ARM_FIELD,
                    "destination": _DESTINATION_FREE_FIELD,
                    "tts_text": _TTS_FIELD,
                    "priority": _PRIORITY_FIELD,
                },
                "required": _MIN_REQUIRED,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "uncover",
            "description": "수건/천 걷기. 예: '수건 걷어줘', '키보드 다시 꺼내줘'.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_object": _TARGET_OBJECT_FIELD,
                    "arm": _ARM_FIELD,
                    "destination": _DESTINATION_FREE_FIELD,
                    "tts_text": _TTS_FIELD,
                    "priority": _PRIORITY_FIELD,
                },
                "required": _MIN_REQUIRED,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "pour",
            "description": "따르기. 예: '물 따라줘'.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_object": _TARGET_OBJECT_FIELD,
                    "arm": _ARM_FIELD,
                    "destination": _DESTINATION_FREE_FIELD,
                    "tts_text": _TTS_FIELD,
                    "priority": _PRIORITY_FIELD,
                },
                "required": _MIN_REQUIRED,
            },
        },
    },
]


# ========================================
# Self-consistency 검증
# ========================================

_EXPECTED_MANIP = frozenset({
    "pick_and_place", "push", "mount", "cover", "uncover", "pour",
})
_TOOL_NAMES = frozenset(t["function"]["name"] for t in MANIPULATION_TOOLS_MINIMAL)

assert _TOOL_NAMES == _EXPECTED_MANIP, (
    f"manipulation 6종 불일치: "
    f"누락={_EXPECTED_MANIP - _TOOL_NAMES}, "
    f"초과={_TOOL_NAMES - _EXPECTED_MANIP}"
)

for _t in MANIPULATION_TOOLS_MINIMAL:
    _req = _t["function"]["parameters"]["required"]
    assert _req == _MIN_REQUIRED, (
        f"{_t['function']['name']} required가 {_MIN_REQUIRED}가 아님: {_req}"
    )
    _props = set(_t["function"]["parameters"]["properties"].keys())
    assert _props == {"target_object", "arm", "destination", "tts_text", "priority"}, (
        f"{_t['function']['name']} properties 누락: {_props}"
    )


# ========================================
# Self-test
# ========================================

if __name__ == "__main__":
    print(f"[Phase 3-B' minimal] tools: {len(MANIPULATION_TOOLS_MINIMAL)}")
    print(f"required fields: {_MIN_REQUIRED}")
    print()
    for tool in MANIPULATION_TOOLS_MINIMAL:
        fn = tool["function"]
        props = list(fn["parameters"]["properties"].keys())
        req = fn["parameters"]["required"]
        desc = fn["description"]
        print(f"  {fn['name']:16s} req={req} props={props}")
        print(f"  {'':16s} desc={desc!r}")
