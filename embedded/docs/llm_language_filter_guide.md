# LLM 다국어 누설 검출 가이드 (S14P31D101-134 후속)

## 배경

기존 검증 하네스(`llm/validation.py`)는 JSON 스키마 + 필드 정규화까지
처리하지만, **tts_text의 다국어 누설은 검출하지 않는다**. Qwen2.5-7B의
다국어 학습 특성으로 한국어 응답에 한자/영문 문장이 섞여 들어가는
경우가 운영 검증에서 발견됨.

본 모듈은 그 검증 영역을 보강한다. 기존 코드는 변경하지 않고 신규
모듈 + 호환 함수만 추가했다.

## 모듈 구성

### llm/language_filter.py (신규)

스마트 휴리스틱 기반 누설 검출.

```python
from llm.language_filter import detect_language_leak, has_language_leak

leaks = detect_language_leak("푹 쉬세요 保重")
# ['保', '重']

leaks = detect_language_leak("iPhone 충전할게요")
# []  # 단일 영문 브랜드는 통과
```

### llm/validation.py (확장)

기존 `validate_response_with_status`는 그대로. 누설 검사 포함 버전 추가:

```python
from llm.validation import validate_response_with_leak_check

obj, is_valid, leaks = validate_response_with_leak_check(
    raw, known_objects={"obj_001"}, check_language_leak=True
)
if leaks:
    # 재요청 트리거
```

### llm/reason.py (확장)

기존 `OllamaReasoner.reason()`은 그대로. 누설 + 동적 힌트 재시도 메서드 추가:

```python
from llm.reason import OllamaReasoner

reasoner = OllamaReasoner()
result = reasoner.reason_with_hint(
    command_text="컵 좀 치워줘",
    context=perception_dict,
    known_objects={"obj_001"},
    max_retries=1,
    check_language_leak=True,
)
```

`reason_with_hint`의 동작:
- 1차 시도 → 누설 발견 시 → 재시도 (system_prompt에 힌트 추가)
- 모든 재시도 실패 → FALLBACK_RESPONSE 반환

## 누설 검출 정책 (옵션 B - 스마트 휴리스틱)

| 입력 | 판정 | 예시 |
|---|---|---|
| 한자/키릴/히라가나/카타카나 | 누설 (개별 문자) | "안녕 保重" → ["保", "重"] |
| 영문 long word (6+자) 2개 이상 | 누설 (단어 단위) | "Beautiful sunshine" → leak |
| 영문 long word 1개 | 통과 | "ChatGPT 모델" → OK |
| 영문 short word (5-) | 통과 | "iPhone, USB, WiFi" → OK |
| 순한국어 | 통과 | "안녕하세요" → OK |

### false positive 방지

iPhone, USB, WiFi, ChatGPT, AI, GPT 같은 **한국에서 일상적으로 쓰는
외국어 약어/브랜드명**이 누설로 잡히지 않도록 휴리스틱 설계.
이게 잡히면 운영에서 재요청 → fallback 폭발 발생.

## 단위 테스트

```bash
cd embedded
.venv/bin/python -m unittest tests.llm.test_language_filter -v
# 22 tests
```

기존 검증 테스트 회귀 확인:

```bash
.venv/bin/python -m unittest tests.llm.test_validation -v
# 28 tests (회귀 0)
```

## 운영 노트

### Cold start 워밍업

(이건 137 티켓에서 이미 구현됨)

LLM cold start 16+초 측정. 시연 직전 dummy 호출 1회 필수.

### System prompt 변경 시 회귀 검증

prompt_v3 또는 다른 system prompt 변경 시:

1. 단위 테스트: `.venv/bin/python -m unittest tests.llm.test_validation tests.llm.test_language_filter -v`
2. 액션 매핑 측정: `python -m llm.test_action_mapping baseline`
3. 누설 검출 회귀: `tests.llm.test_language_filter`

세 단계 모두 통과해야 변경 머지.

### inject_failure_hint 효과

운영 통합 테스트에서는 1차 100% 성공으로 hint 발동 없었음.
힌트 동작 자체는 mock 단위 테스트로 검증됨. 운영 1차 실패율이
올라가면 효과 측정 가능.

## 호환성 보증

- 기존 `validate_response()`, `validate_response_with_status()` 시그니처 변경 없음
- 기존 `OllamaReasoner.reason()` 시그니처 변경 없음
- 기존 호출자(reason.py, test_action_mapping.py 등) 변경 없음
- 신규 함수/메서드는 명시적 호출이 필요한 별도 API
