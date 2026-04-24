# Gemma 4 E4B POC 결론

> 작성일: 2026-04-24
> 담당: 김현준
> 실험 기간: 2026-04-23 ~ 2026-04-24 (약 1.5일)
> 상태: ✅ 결론 도출 — Phase 6(Go/No-Go 회의) 준비 완료

## Executive Summary

- **Gemma 4 E4B로 DeskMate 12-action 전체 교체는 불가.** 최종 정확도 56.7% (17/30), 기준 80% 미달. 심층 분석 시 manipulation은 **0/13 (스키마 엄격 준수 기준)** — 어떤 필드 설정에서도 실사용 불가.
- **단순 action 카테고리(gesture / speak / mode)는 94.1% (16/17) 달성.** 이 영역에서는 Gemma가 Qwen과 동등 이상.
- **권고: 권고 B(하이브리드)가 가장 현실적, 단 라우터 설계 복잡도 고려 필요. 권고 A(현상 유지)도 보수적 대안.**

## 1. POC 배경

- **목적**: Qwen 2.5-7B를 Gemma 4 E4B로 대체 가능한지 데이터 기반 판단.
- **직접 동기**: 2호기(Jetson)에서 ACT 정책 모델과 Qwen이 동시 상주 시 OOM 발생 → LLM을 더 가벼운 모델로 옮기면 메모리 해방.
- **Go/No-Go 기준**: action 정확도 ≥ 90% (최소 80%), E2E 지연 Qwen +1초 이내, 한국어 품질 동등 이상, 2호기 메모리 해방.
- **범위**: 프롬프트 엔지니어링 + 벤치마크. 모델 파인튜닝은 범위 밖.

## 2. Phase별 실험 요약

### Phase 1 — 인프라 구축

갤럭시북(Samsung 960XFH, RTX 4050 Laptop 6GB, i7-13700H, 32GB RAM)에 Ollama + Gemma 4 E4B 설치. 실측 VRAM 3.3GB로 기획 예상(7GB) 대비 매우 여유. Jetson에서 `192.168.100.155:11434` 접근 OK. `think: false` 시 E2E 지연 3.99초(ON 대비 5.2배). → **인프라 측면의 Go 기준은 모두 충족**.

### Phase 2 — Function Calling 돌파구

prompt_v3 (Qwen 전용)를 Gemma에 그대로 사용: **23.3% (7/30)**. 실패 23건 전부 `speak_only` FALLBACK 회귀. Thinking ON/OFF 무관하게 동일 수치 → Thinking은 주범 아님. 단일 케이스 진단 결과 Gemma가 v3 스키마를 이해 못해 필드명/enum을 임의로 재생성(`{object_id, action:"move", target_location:"kitchen"}` 등).

돌파구: 간단 시스템 프롬프트 + `tools=[pick_and_place, speak_only]` 2 tools로 "컵 치워줘" 단일 케이스 테스트 → **스키마 100% 준수, 4초**. `tools=[...]` 네이티브 Function Calling이 Gemma에 훨씬 강력한 제약으로 작동.

### Phase 3-A — Tools Schema 설계

`embedded/llm/tools_schema.py`에 12종 VALID_ACTIONS 전부를 OpenAI 호환 function schema로 정의. `validation.py`를 SSoT로 유지(모든 enum/제약 import). prompt_v3의 판단 규칙(tap 조건, protected 거부, heavy→both 등)을 각 function description에 이식. 자기일관성 assert 2개(`_TOOL_NAMES == VALID_ACTIONS`, `_TOOLS_WITHOUT_TARGET == _TARGETLESS_ACTIONS`).

### Phase 3-B — 카테고리별 벤치 (12 tools를 4 카테고리로 쪼갬)

| 카테고리 | tools 수 | 결과 | 정확도 |
|---|---|---|---|
| manipulation | 6 | 1/13 | **7.7%** |
| gesture | 4 | 8/8 | **100%** |
| speak | 1 | 5/5 | **100%** |
| mode | 1 | 3/4 | 75% |
| **Overall** | — | **17/30** | **56.7% (목표 80% 미달)** |

**가장 중요한 발견**: manipulation 실패 12건 중 **11건이 `no_tool_call`** — Gemma가 tool_calls 배열을 비우고 텍스트만 반환. 가설: 5 required fields가 Gemma의 한 번에 채울 수 있는 임계를 넘음.

### Phase 3-B' — manipulation 필드 축소 후속 실험

- **표면 결과**: 2/13 (15.4%), Delta +7.7pp — POC 측정 스크립트 출력 그대로
- **심층 결과 (스키마 엄격 준수)**: **0/13 (0%)** — 필드 뭉침을 실패로 재분류
  - pr1, pr2 "성공"의 실측 `got_args`: `{"target_object": "obj_bottle,target_location:obj_cup"}`
  - Gemma는 제약이 느슨해지자 destination 정보를 버리지 않고 target_object 문자열에 쉼표·콜론으로 압축
  - downstream에서 이를 object_id로 조회하면 실패 → **포맷상 tool call은 맞지만 파이프라인 입력으로 쓸 수 없음**
- `no_tool_call` 11→8로 감소(부분 개선), 대신 `hallucinated_tool` 3건 등장
- 새로운 발견: Gemma가 한국어→영문 tool name 매핑에서 자기 내부의 prior를 우선함 (§3-B 참조)

## 3. 결정적 통찰 3가지 — 관찰 증거 기반

### §3-A 필드 복잡도 임계값 — Gemma의 두 가지 실패 지대

Phase 3-B (5 required) ↔ Phase 3-B' (3 required) 대비는 **단일 경계선이 아니라 두 개의 서로 다른 실패 지대**를 드러냈다.

**5 fields 지대: tool call 자체 포기.** Phase 3-B manipulation 실패 12건 중 11건(91.7%)이 `no_tool_call`. `raw_content` 실측:

- **완전 침묵** (`raw_content=""`): pp1, pp2, ps2, mt1 등 대부분
- **대화 회귀**:
  - pp3 "모니터 옮겨줘" → `"사용자님, 모니터를 어디로 옮겨 드릴까요? 혹시 특정 위치가 있으신가요?"`
  - ps1 "물병 이쪽으로 밀어줘" → `"물병을 밀어주는 동작은 제가 할 수 있는 동작이 아닙니다."`

두 번째 패턴이 특히 심각: Gemma는 schema에 정의된 `push` tool의 존재를 **인식하지 못하거나 무시**하고, 자기가 할 수 없는 동작이라고 **선언**한다.

**3 fields 지대: 시도는 하지만 스키마 무시.** `no_tool_call`이 11→8로 줄어드는 대신, "성공" 처리된 pour 2건조차 필드 뭉침:

```
target_object = "obj_bottle,target_location:obj_cup"
```

Gemma는 required에서 제외된 destination을 **버리지 않고** target_object 값 안에 자기 방식으로 압축해 넣었다. 표면 스키마는 통과, 실제 사용은 불가.

**임계값 결론**: manipulation은 어떤 필드 설정에서도 불가. 5 fields에서 tool call 포기, 3 fields에서 tool call은 나오되 필드 규약 무시. 엄격 기준 정답률은 Phase 3-B 7.7% → Phase 3-B' **0%**.

### §3-B Tool name 매핑 한계 — Gemma의 내부 prior(사전 학습된 기본 가정)가 우리 schema를 덮어쓴다

Phase 3-B' `hallucinated_tool` 3건은 우리 schema를 "참고는 하되 덮어쓴다"는 사실을 보여준다:

| 입력 | 생성한 tool name | 생성한 args |
|---|---|---|
| "모니터 옮겨줘" | `move_object` | `{object_name: "obj_monitor", target_location: "desk"}` |
| "폰 거치대에 올려줘" | `place_object` | `{object_name: "obj_phone", target_location: "obj_phone_stand"}` |
| "키보드 다시 꺼내줘" | `unspecified` | `{}` |

주목할 점:

- **tool name이 영문 동사 중심**: `move_object`, `place_object`는 Gemma 학습 데이터에 흔한 "일반적 로봇 조작 tool" 이름
- **필드명이 `object_name`**: 우리가 정의한 `target_object`가 아님. Gemma의 prior가 이 이름을 더 친숙하게 여김
- **Phase 2 Test 3의 prompt_v3 실패와 동일 패턴**: `{object_id, action:"move", target_location}` — 다른 실험 경로에서도 Gemma는 자기 내부 "로봇 조작 선험"을 먼저 불러낸다

**대조적으로 성공한 pour**: "따라줘" → `pour`. Gemma의 prior와 우리 schema의 tool name이 **우연히 일치**한 케이스. 한국어 "따라줘"가 영어 `pour`로 직관 매핑.

**매핑 결론**: Gemma 4 E4B는 한국어 명령을 받으면 **자기 내부의 영문 동사 중심 tool 선험을 먼저 활성화**한다. 우리가 공급하는 custom schema는 그 prior를 이기지 못한다. "치우다=pick_and_place", "밀다=push", "덮다=cover" 같은 맥락 의존적 한국어-영문 매핑은 **구조적으로 어려움** — 프롬프트 튜닝 범위 밖.

### §3-C 카테고리별 극명한 차이 — 경계선은 복잡도 × 매핑 직관성

§3-A와 §3-B를 결합하면 카테고리 격차가 깔끔하게 설명된다:

| 카테고리 | required 수 | tool-명령 매핑 | 결과 (엄격 기준) |
|---|---|---|---|
| **manipulation** | 5 | 한국어→영문 **간접** (치우다 ≠ pick_and_place) | **0/13 (0%)** |
| gesture | 3 | **직접** (두드림=tap, 손흔들기=wave_hand) | 8/8 (100%) |
| speak | 2 | 선택지 1개 | 5/5 (100%) |
| mode | 3 (destination enum) | enum이 강제 | 3/4 (75%) |

경계선 = **(a) required ≤ 3 + (b) tool name이 한국어 동작 표현과 직관 매핑**. 둘 다 만족 → 90%+. 하나라도 어긋남 → 급락.

**mode의 1건 실패(ms3 "넷플릭스 볼래")는 destination enum 오선택이 아니라 `no_tool_call`.** 1 tool + enum이라는 가장 강한 제약 설정에서도 Gemma가 tool call 자체를 포기하는 케이스가 발생함 — enum도 완벽 방어책은 아님. 다만 3/4 (75%)로 다른 복잡 카테고리 대비 유의미하게 높은 수준.

**통찰 보강**: enum 제약조차 Gemma의 tool call 회피 성향을 완전히 막지 못한다. 이 회피 성향은 전 카테고리 공통 — 차이는 **빈도**일 뿐 (manipulation 91.7% vs mode 25% 회피율).

**통찰 결론**: Gemma 4 E4B는 **단순 action + 직관 매핑**에서만 Qwen 대체 가능. DeskMate의 manipulation 6종은 **두 기준 모두에서 경계선 바깥**이라 어떤 프롬프트·schema 튜닝으로도 회복 난망.

## 4. 권고안

### 권고 A — Qwen 유지 (보수적 안전판)

- **액션**: 현재 시스템 그대로. `reason.py`의 `OllamaReasoner + SYSTEM_PROMPT_V3` 유지.
- **장점**: 회귀 제로. Qwen의 prompt_v3 정확도 그대로.
- **단점**: 2호기 ACT OOM 문제는 본 POC로 미해결. GPU 시분할 / ACT 양자화 / 별도 LLM 서버 분리 등 **다른 경로**로 풀어야 함.
- **선택 조건**: 라우터 추가 복잡도를 감당할 팀 여력이 없고, 2호기 OOM을 다른 방식으로 해결할 계획이 있을 때.

### 권고 B — 하이브리드 (권장 검토) ⭐

- **액션**: action 12종을 두 경로로 라우팅.
  - **manipulation 6종** → Qwen 2.5-7B + prompt_v3 (기존 Jetson 경로 유지)
  - **gesture / speak / mode 6종** → Gemma 4 E4B + Function Calling (갤럭시북)
- **필요 신규 구성요소**:
  - **명령 사전 라우터**: 사용자 발화를 "물리 조작 의도 vs 그 외"로 분류.
    - **(i) KLUE-BERT 계열 fine-tune** — 높은 정확도 기대, 학습 데이터 수집 + 실험 필요. **비용: 1~2주**
    - **(ii) 규칙 기반 키워드 라우팅** ("치워/옮겨/덮어/충전/따라" → Qwen, 나머지 → Gemma) — 중간 정확도, 즉시 구현. **비용: 1일**
    - **(iii) Gemma 먼저 → `no_tool_call`/`hallucinated_tool` 발생 시 Qwen 폴백** — 구현 간단, 지연 누적 + 폴백 빈도 미지수. **비용: 2~3일 (실측 포함)**
  - **validation 계층**: 두 경로 출력을 동일 action dict 스키마로 수렴 (Phase 3-C 예정의 `fc_to_action_dict` 확장)
- **장점**:
  - gesture/speak/mode에서 Gemma 94.1% 활용 — Qwen 대비 동등 이상으로 기대
  - 2호기 부하 일부 이관 → ACT OOM 완화 가능
- **단점**:
  - 시스템 복잡도 증가 (구성요소 2배, 네트워크 의존성 추가)
  - **라우터 오류가 새 실패 모드**: 오분류 시 manipulation이 Gemma로 가면 0%, speak가 Qwen으로 가면 프롬프트 정합 문제. **라우터 정확도 ≥ 95% 필요**
- **Go 기준 만족 여부**:
  - action 정확도: gesture/speak/mode에서 94%, manipulation은 Qwen 수준 유지 → **조건부 충족 가능**
  - 2호기 메모리 해방: 부분 달성 (gesture/speak/mode 이관분)
  - 복잡도 비용: **평가 주체는 팀**
- **권고 수준**: 팀 회의에서 라우터 복잡도 vs 2호기 OOM 해결 가치를 저울질. POC 데이터만으로는 **"하이브리드가 기술적으로 가능"** 까지만 결론.

### 권고 C — Gemma 4 E4B 전체 교체 (**기각**)

**심층 발견 반영으로 기각 근거가 정량·정성 양면에서 강화됨**:

1. **표면 수치만 봐도 탈락**: 56.7% (17/30) < 80% 기준.
2. **엄격 기준 적용 시 manipulation 0/13 — 어떤 필드 설정으로도 회복 불가**:
   - 5 fields: 91.7%가 `no_tool_call` (tool 존재 자체를 부정하는 대화 회귀 포함)
   - 3 fields: tool call은 나오지만 필드 뭉침(pour) 또는 `hallucinated_tool`(`move_object`, `place_object`)
   - 중간 설정(4 fields 등)은 검증 안 했지만, 두 경계 모두 실패한 양상을 볼 때 개선 기대 낮음
3. **근본 원인은 모델 내부 prior**: Gemma는 한국어 manipulation 명령을 자기 학습 데이터의 영문 동사 중심 tool로 해석. 이는 **프롬프트·schema 엔지니어링 범위 밖** — fine-tuning 또는 모델 교체 필요.
4. **결론**: 현재의 Gemma 4 E4B 모델·한국어 명령·DeskMate 12-action 조합 **자체가 불가능** 선언.

**재검토 가능 조건**:

- Gemma 4 더 큰 변종(E8B 등) 출시 후 재벤치
- 한국어 도메인 fine-tune 버전 등장

> (영문 동사 중심 action 재설계 같은 **근본 아키텍처 변경은 별도 논의 — 본 POC 범위 밖**)

## 5. 재현성

### 실험 환경

- **1호기 (LLM 서빙)**: Samsung Galaxy Book 960XFH, Windows 11 24H2, RTX 4050 Laptop 6GB, i7-13700H, 32GB RAM. IP `192.168.100.155`
- **2호기 (벤치 실행 + 기존 Qwen)**: Jetson. IP `192.168.10.2`
- **Ollama (갤럭시북)**: `OLLAMA_HOST=0.0.0.0:11434`, `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=f16`, `OLLAMA_CONTEXT_LENGTH=2048`, `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_KEEP_ALIVE=-1`
- **모델**: `gemma4:e4b` (8.0B params, Q4_K_M, 9.6GB file), `qwen2.5:7b-instruct-q4_K_M` (비교 기준)

### 코드 아티팩트

- **브랜치**: `poc-gemma-phase3` (로컬 전용, 2호기)
- **참조 커밋**: `ceac7a1` (poc-gemma-phase3 로컬 브랜치, 2호기)

  > 본 브랜치는 local-only. origin 동기화 시 별도 티켓으로 공식 복원 예정 (복구 작업 배경은 `memory/project_gemma4_thinking_poc.md` 참조).

- **신규 파일**:
  - `embedded/llm/tools_schema.py` (Phase 3-A, 12 function schema)
  - `embedded/llm/tools_schema_minimal.py` (Phase 3-B', manipulation 필드 축소)
  - `embedded/llm/run_phase3b_prime.py` (Phase 3-B' 실행)
- **수정 파일**:
  - `embedded/llm/test_action_mapping.py` (`baseline` / `fc` 서브커맨드)

### 실행 명령

```bash
cd embedded

# Phase 3-B: 카테고리별 FC 벤치 (기본)
PYTHONUNBUFFERED=1 .venv/bin/python -m llm.test_action_mapping

# Phase 3-B': manipulation 필드 축소 실험
PYTHONUNBUFFERED=1 .venv/bin/python -m llm.run_phase3b_prime

# Qwen 베이스라인 (비교용)
PYTHONUNBUFFERED=1 .venv/bin/python -m llm.test_action_mapping baseline
```

### 결과 파일

| 파일 | 실험 |
|---|---|
| `results/gemma4_e4b_thinking_on.json` | Phase 2 baseline (prompt_v3 + think ON) |
| `results/gemma4_e4b_thinking_off.json` | Phase 2 baseline (think OFF) |
| `results/gemma4_e4b_function_calling_poc.json` | Phase 2 FC 단일 케이스 돌파구 |
| `results/gemma4_e4b_phase3_by_category_20260424_143954.json` | Phase 3-B |
| `results/gemma4_e4b_phase3b_prime_minimal_20260424_151829.json` | Phase 3-B' |

## 6. 향후 탐색 방향 (참고)

본 POC 결론은 **현재의 Gemma 4 E4B 모델 × DeskMate 12-action 조합**에 한정. 별도 검토 가치가 있는 방향 (팀 회의 우선순위 순):

1. **2단계 라우팅 본격 구현** — 권고 B 채택 시 직결. 라우터 자체의 정확도 측정과 폴백 전략(iii)의 실측 지연이 선행 과제. **가장 긴급**.
2. **Qwen 2.5 + Function Calling 조합** — 현 Qwen은 JSON 모드로만 호출 중. Qwen이 FC를 지원하면 `tools_schema.py` 그대로 이식해 **Qwen FC vs Qwen JSON** 비교 가능. 기존 자산 재활용 가치.
3. **Gemma 4 E2B 시도** — 더 작지만 한국어 이해도는 E4B와 유사 수준일 가능성. 2호기에 직접 탑재해 네트워크 의존성 제거 가능. 흥미로우나 당장 필요 없음.
4. **더 큰 Gemma 변종** — E8B 등 출시 시 동일 프로토콜로 재벤치. 본 POC 스크립트(`tools_schema.py`, `test_action_mapping.py fc`) 재사용 가능. **외부 조건 의존**.

## 부록 A — 실험 데이터 요약

| Phase | 실험 | 정확도 | 비고 |
|---|---|---|---|
| 2 baseline | prompt_v3 + thinking ON | 23.3% (7/30) | Qwen 전용 프롬프트, Gemma가 스키마 미준수 |
| 2 baseline | prompt_v3 + thinking OFF | 23.3% (7/30) | Test 1과 동일 → Thinking 영향 없음 |
| 2 돌파구 | FC 단일 케이스 (2 tools) | 100% (1/1) | Function Calling 가능성 확인 |
| **3-B** | FC by category (12 tools → 1~6/카테고리) | **56.7% (17/30)** | manipulation 7.7% / gesture 100% / speak 100% / mode 75% |
| 3-B' | manipulation minimal (3 required, 1-line desc) | 표면 15.4% / **엄격 0%** | pour 2건이 필드 뭉침(`target_object="obj_bottle,target_location:obj_cup"`)으로 엄격 기준 0점 |

## 부록 B — 배운 교훈

- **프롬프트는 이식 가능한 자산이 아니다.** Qwen 용 v3를 Gemma에 주면 23%. 모델 교체 시 프롬프트도 재설계 전제로 계획하기.
- **모델의 네이티브 구조화 출력 경로를 먼저 확인.** Function Calling, JSON mode, guided decoding 등. 프롬프트 엔지니어링은 이 경로 위에서만 효과적.
- **단일 케이스 진단이 대규모 벤치보다 빠를 수 있다.** Phase 2 Test 3(1건)이 Test 1~2(30건씩)보다 원인을 명확히 드러냈음. 정확도가 애매한 낮은 값일 때 통계보다 하나 파헤치기.
- **실패의 일관성은 신호다.** Phase 3-B manipulation이 전부 `no_tool_call`이라는 사실이 "필드 복잡도 임계" 가설로 이어졌고, Phase 3-B' 후속으로 검증(일부 지지)·반증(필드 뭉침, 한국어-영문 매핑 한계)을 동시에 얻음.
- **"표면 성공"을 엄격하게 재검증하는 습관.** Phase 3-B' pour 성공은 JSON 필드 뭉침이라는 숨은 문제를 숨기고 있었다. `is_valid` 체크만으로는 부족 — `got_args` 내부 값까지 들여다보는 2단계 검증이 필요.

---

**작성**: 2026-04-24 김현준 (SSAFY S14 D101)
**POC 기간**: 2026-04-23 ~ 2026-04-24 (1.5일)
**재현 가능 아티팩트**: `poc-gemma-phase3` branch (commit `ceac7a1`, 2호기 local)
