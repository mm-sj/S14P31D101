"""DeskMate Function Calling Tools Schema (Phase 3-A).

Ollama `/api/chat`의 `tools=[...]` 파라미터에 그대로 넣을 수 있는
OpenAI 호환 function schema 리스트. Gemma 4 E4B가 prompt_v3 전체 프롬프트
없이도 DeskMate 12 action의 스키마를 준수하도록 유도한다.

설계 원칙 (docs/07_phase3_plan.md §A):
- Single Source of Truth = validation.py. 모든 enum/제약은 여기서 import.
- mode_switch의 destination만 enum, 나머지 action은 free string + description
  으로 유도 (validation.py의 실제 검증 범위와 정합; docs/06_phase2_findings
  에서 확인).
- prompt_v3의 판단 규칙(tap 제한, protected 거부, heavy→both, 실시간 정보
  거절 등)을 각 function description에 이식하여, Function Calling 경로에서도
  동일한 판단을 유도.
- 12개 function name은 VALID_ACTIONS와 정확히 일치 (self-consistency assert).
- target_object 미보유 function 6종은 _TARGETLESS_ACTIONS와 정확히 일치
  (self-consistency assert).

사용:
    from llm.tools_schema import DESKMATE_TOOLS
    resp = ollama.chat(
        model="gemma4:e4b",
        messages=[{"role": "system", "content": SHORT_SYSTEM_PROMPT}, ...],
        tools=DESKMATE_TOOLS,
        think=False,
    )
"""
from __future__ import annotations

from llm.validation import (
    VALID_ACTIONS,
    VALID_ARMS,
    VALID_MODE_DESTINATIONS,
    PRIORITY_RANGE,
    _TARGETLESS_ACTIONS,
)

# ========================================
# 공통 필드 상수
# ========================================

_TTS_FIELD = {
    "type": "string",
    "description": (
        "사용자에게 읽어줄 한국어 문장. 친근한 존댓말 + 짧은 종결어미 "
        "('~게요!', '~할까요?', '~어요!') 사용. "
        "금지: '~드리겠습니다', '~하겠습니다', '~니다' 등 딱딱한 격식체. "
        "좋은 예: '컵 정리할게요!', '스트레칭 해보시는 건 어떨까요?', "
        "'집중 모드로 전환할게요!'. "
        "fragile=true 물체에 행동할 땐 조심히 다룬다는 안내 포함."
    ),
}

_PRIORITY_FIELD = {
    "type": "integer",
    "minimum": min(PRIORITY_RANGE),
    "maximum": max(PRIORITY_RANGE),
    "description": (
        "우선순위 1~5. "
        "1=대화/정보 응답/거절, 2=모드 전환, 3=일반 명령 수행, "
        "4=건강 경고(졸음/거북목), 5=긴급 안전(E-Stop 등)."
    ),
}

_ARM_FIELD = {
    "type": "string",
    "enum": sorted(a for a in VALID_ARMS if a is not None),
    "description": (
        "사용할 팔. heavy=true인 물체는 반드시 'both'. "
        "그 외엔 물체의 position(좌/우)에 가까운 쪽 선택."
    ),
}

_TARGET_OBJECT_FIELD = {
    "type": "string",
    "description": (
        "대상 물체의 object_id (예: 'obj_cup', 'obj_pen', 'obj_monitor'). "
        "context.objects 배열에 존재하는 id만 사용."
    ),
}

# 비-mode_switch 용 destination. 옵션 B(free string + 완화 장치).
_DESTINATION_FREE_FIELD = {
    "type": "string",
    "description": (
        "목적지. 영문 위치 코드 권장 ('home', 'tray', 'shelf' 등). "
        "불확실하면 'home' 사용. 한국어 자유 문자열 비권장."
    ),
}

# mode_switch 전용 destination. 유일하게 enum 강제.
_DESTINATION_MODE_FIELD = {
    "type": "string",
    "enum": sorted(VALID_MODE_DESTINATIONS),
    "description": "전환할 모드 (focus/outing/movie/game 중 하나).",
}

# ========================================
# 12종 function 정의
# ========================================

DESKMATE_TOOLS = [
    # -------- 1. pick_and_place (target 있음) --------
    {
        "type": "function",
        "function": {
            "name": "pick_and_place",
            "description": (
                "물체를 집어서 목적지로 이동한다. 예: '컵 치워줘', '펜 정리해줘', "
                "'모니터 옮겨줘'. 물체가 원래 자리에서 벗어났거나(is_displaced=true) "
                "사용자가 명시적으로 치움/정리/이동을 요청할 때 사용. "
                "heavy=true인 물체는 arm='both' 필수. "
                "fragile=true인 물체는 tts_text에 조심히 다룬다는 안내 포함. "
                "destination이 불확실하면 'home' 기본값 사용."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "target_object": _TARGET_OBJECT_FIELD,
                    "arm": _ARM_FIELD,
                    "destination": _DESTINATION_FREE_FIELD,
                    "tts_text": _TTS_FIELD,
                    "priority": _PRIORITY_FIELD,
                },
                "required": [
                    "target_object", "arm", "destination", "tts_text", "priority",
                ],
            },
        },
    },

    # -------- 2. push (target 있음) --------
    {
        "type": "function",
        "function": {
            "name": "push",
            "description": (
                "물체를 밀어서 이동시킨다. pick_and_place와 달리 집지 않고 "
                "표면을 따라 민다. 예: '물병 이쪽으로 밀어줘', '컵 저쪽으로 밀어줘', "
                "'물 줘'(사용자 쪽으로 미는 해석). "
                "destination에는 미는 방향/위치 코드 ('user', 'home', 'left', 'right' 등)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "target_object": _TARGET_OBJECT_FIELD,
                    "arm": _ARM_FIELD,
                    "destination": _DESTINATION_FREE_FIELD,
                    "tts_text": _TTS_FIELD,
                    "priority": _PRIORITY_FIELD,
                },
                "required": [
                    "target_object", "arm", "destination", "tts_text", "priority",
                ],
            },
        },
    },

    # -------- 3. mount (target 있음) --------
    {
        "type": "function",
        "function": {
            "name": "mount",
            "description": (
                "거치대/충전대에 물체를 부착하거나 올린다. "
                "예: '핸드폰 충전해줘'(폰을 충전 거치대에 거치), "
                "'폰 거치대에 올려줘'. "
                "destination에는 거치대 위치 코드 (예: 'phone_dock', 'charger')."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "target_object": _TARGET_OBJECT_FIELD,
                    "arm": _ARM_FIELD,
                    "destination": _DESTINATION_FREE_FIELD,
                    "tts_text": _TTS_FIELD,
                    "priority": _PRIORITY_FIELD,
                },
                "required": [
                    "target_object", "arm", "destination", "tts_text", "priority",
                ],
            },
        },
    },

    # -------- 4. tap (targetless) --------
    {
        "type": "function",
        "function": {
            "name": "tap",
            "description": (
                "책상을 가볍게 두드려 주의를 환기한다. "
                "오직 졸음 감지(drowsy.is_drowsy=true)일 때만 사용. "
                "거북목(neck_angle이 높고 drowsy=false)은 tap이 아니라 "
                "speak_only로 자세 교정 안내. priority=4 기본."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "arm": _ARM_FIELD,
                    "tts_text": _TTS_FIELD,
                    "priority": _PRIORITY_FIELD,
                },
                "required": ["arm", "tts_text", "priority"],
            },
        },
    },

    # -------- 5. cover (target 있음) --------
    {
        "type": "function",
        "function": {
            "name": "cover",
            "description": (
                "수건/천으로 물체를 덮는다. 예: '키보드 덮어줘', '수건으로 덮어줘'. "
                "영화 모드로 전환될 때 키보드를 덮는 시나리오에도 사용."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "target_object": _TARGET_OBJECT_FIELD,
                    "arm": _ARM_FIELD,
                    "destination": _DESTINATION_FREE_FIELD,
                    "tts_text": _TTS_FIELD,
                    "priority": _PRIORITY_FIELD,
                },
                "required": [
                    "target_object", "arm", "destination", "tts_text", "priority",
                ],
            },
        },
    },

    # -------- 6. uncover (target 있음) --------
    {
        "type": "function",
        "function": {
            "name": "uncover",
            "description": (
                "덮여 있던 수건/천을 걷어낸다. "
                "예: '수건 걷어줘', '키보드 다시 꺼내줘'. "
                "집중 모드로 복귀할 때 키보드 덮개를 걷는 시나리오에도 사용."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "target_object": _TARGET_OBJECT_FIELD,
                    "arm": _ARM_FIELD,
                    "destination": _DESTINATION_FREE_FIELD,
                    "tts_text": _TTS_FIELD,
                    "priority": _PRIORITY_FIELD,
                },
                "required": [
                    "target_object", "arm", "destination", "tts_text", "priority",
                ],
            },
        },
    },

    # -------- 7. pour (target 있음) --------
    {
        "type": "function",
        "function": {
            "name": "pour",
            "description": (
                "주전자/물병에서 다른 용기로 따른다. "
                "예: '물 따라줘', '물 좀 따라줄래'. "
                "target_object는 따를 용기(물병 등), "
                "destination은 받을 용기(예: 'cup')."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "target_object": _TARGET_OBJECT_FIELD,
                    "arm": _ARM_FIELD,
                    "destination": _DESTINATION_FREE_FIELD,
                    "tts_text": _TTS_FIELD,
                    "priority": _PRIORITY_FIELD,
                },
                "required": [
                    "target_object", "arm", "destination", "tts_text", "priority",
                ],
            },
        },
    },

    # -------- 8. home (targetless) --------
    {
        "type": "function",
        "function": {
            "name": "home",
            "description": (
                "양팔을 홈 포지션(기본 휴식 자세)으로 복귀시킨다. "
                "예: '원래 자세로', '팔 접어줘'. "
                "태스크 완료 후 자동 복귀에도 사용."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "arm": _ARM_FIELD,
                    "tts_text": _TTS_FIELD,
                    "priority": _PRIORITY_FIELD,
                },
                "required": ["arm", "tts_text", "priority"],
            },
        },
    },

    # -------- 9. speak_only (targetless, 비물리) --------
    {
        "type": "function",
        "function": {
            "name": "speak_only",
            "description": (
                "물리 동작 없이 음성 응답만 한다. 아래 5가지 맥락에서 사용: "
                "(1) 일상 대화 — '배고파', '심심해' 같은 잡담. "
                "(2) 되묻기 — '그거', '이거', '저거' 같이 대상이 불명확하면 "
                "절대 추측하지 말고 반드시 되물을 것. "
                "(3) 실시간 정보 거절 — 날씨/시간/뉴스는 '확인할 수 없어요'. "
                "(4) protected=true 거부 — 노트북 등 보호 설정 물체에 대한 "
                "행동 요청은 거부. "
                "(5) 수행 불가 요청 거절 — 유튜브/넷플릭스 재생, 앱 조작 등 "
                "로봇이 물리적으로 할 수 없는 요청은 솔직히 거절. "
                "거북목(neck_angle 높고 drowsy=false)일 때도 tap이 아니라 "
                "speak_only로 자세 교정 안내. "
                "command=null이고 자율 트리거 상황도 아니면 speak_only."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "tts_text": _TTS_FIELD,
                    "priority": _PRIORITY_FIELD,
                },
                "required": ["tts_text", "priority"],
            },
        },
    },

    # -------- 10. wave_hand (targetless) --------
    {
        "type": "function",
        "function": {
            "name": "wave_hand",
            "description": (
                "손을 흔들어 인사하거나 주의를 환기한다. "
                "예: '손 흔들어봐', '안녕'(사용자 인사에 응답)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "arm": _ARM_FIELD,
                    "tts_text": _TTS_FIELD,
                    "priority": _PRIORITY_FIELD,
                },
                "required": ["arm", "tts_text", "priority"],
            },
        },
    },

    # -------- 11. fold_towel (targetless) --------
    {
        "type": "function",
        "function": {
            "name": "fold_towel",
            "description": (
                "책상 위 수건을 접는다. "
                "예: '수건 접어줘', '수건 좀 접어줄래'."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "arm": _ARM_FIELD,
                    "tts_text": _TTS_FIELD,
                    "priority": _PRIORITY_FIELD,
                },
                "required": ["arm", "tts_text", "priority"],
            },
        },
    },

    # -------- 12. mode_switch (targetless, destination enum) --------
    {
        "type": "function",
        "function": {
            "name": "mode_switch",
            "description": (
                "DeskMate의 4가지 모드를 전환한다. destination은 반드시 영문 enum "
                "하나: "
                "focus=집중/공부/업무 시작 ('집중 모드', '공부할래', '일 해야지', "
                "'작업 시작'). "
                "outing=외출/퇴근/자리 비움 ('퇴근', '나갈래', '잠깐 나갔다 올게', "
                "'집에 갈래'). "
                "movie=휴식/영상 시청 ('영화 모드', '넷플릭스 볼래', '쉬고 싶어'). "
                "game=게임 — '게임할래', '롤', '스팀', '배그', '디아블로', "
                "'오버워치' 등 게임 플랫폼/명칭이 언급되면 반드시 game. "
                "주의: '유튜브 재생해줘', '영화관 갈래' 같은 단순 외부 활동/앱 "
                "조작은 모드 전환이 아니라 speak_only로 거절. "
                "tts_text는 '집중/외출/영화/게임 모드로 전환할게요!' 형식. "
                "priority=2 기본."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "destination": _DESTINATION_MODE_FIELD,
                    "tts_text": _TTS_FIELD,
                    "priority": _PRIORITY_FIELD,
                },
                "required": ["destination", "tts_text", "priority"],
            },
        },
    },
]

# ========================================
# Self-consistency 검증
# ========================================

_TOOL_NAMES = frozenset(t["function"]["name"] for t in DESKMATE_TOOLS)

assert _TOOL_NAMES == VALID_ACTIONS, (
    f"tools_schema ↔ validation 불일치: "
    f"tools에만={_TOOL_NAMES - VALID_ACTIONS}, "
    f"validation에만={VALID_ACTIONS - _TOOL_NAMES}"
)

_TOOLS_WITHOUT_TARGET = frozenset(
    t["function"]["name"]
    for t in DESKMATE_TOOLS
    if "target_object" not in t["function"]["parameters"].get("properties", {})
)

assert _TOOLS_WITHOUT_TARGET == _TARGETLESS_ACTIONS, (
    f"targetless 집합 불일치: "
    f"tools에만={_TOOLS_WITHOUT_TARGET - _TARGETLESS_ACTIONS}, "
    f"validation에만={_TARGETLESS_ACTIONS - _TOOLS_WITHOUT_TARGET}"
)

# ========================================
# Self-test
# ========================================

if __name__ == "__main__":
    print(f"Total tools: {len(DESKMATE_TOOLS)}")
    print(f"Action names: {sorted(_TOOL_NAMES)}")
    print()
    for tool in DESKMATE_TOOLS:
        fn = tool["function"]
        props = list(fn["parameters"].get("properties", {}).keys())
        required = fn["parameters"].get("required", [])
        print(f"  {fn['name']:16s} props={props} required={required}")
