# S14P31D101-302 LLM 경량 모델 PoC 결과

> 작성: 2026-04-30
> 선행 티켓: S14P31D101-301 (음성 e2e 병목 측정)
> 측정 환경: Jetson Orin Nano Super 8GB (2호기), Jabra SPEAK 410, KEEP_ALIVE=5m(warm), prompt_v3
> 브랜치: `S14P31D101-302-feat-llm-think-em`

## 요약

3종 후보 + 적합화 1종 측정 결과, **C' (qwen3:1.7b-q4_K_M, `--think false`)가 7/7 KPI 통과로 유일한 합격 후보**. baseline qwen2.5:7b 대비 LLM 추론 시간 39.6s → 2.4s (16.5배 개선), GPU 100% 적재, action mapping 80.0%, 시연 신뢰성 결함(cycle 2+ OOM) 해소.

**권장: C' 1순위 채택**. 차순위 A(qwen2.5:3b, 정확도 +3.3%p지만 속도 −3.4s 열위).

채택 결정 시 운영 변경 폭 1줄(`OllamaReasoner.reason()` 호출부에 `think=False` 명시) — 별도 plan(Phase 5).

## Phase 0: GPU 적재 사전 점검

각 모델 `keep_alive=30s` per-request 호출 후 즉시 `ollama ps`. 운영 KEEP_ALIVE=0 환경 그대로 두고 측정 시점만 상주 강제.

| 모델 | SIZE (적재) | PROCESSOR | CONTEXT | GPU fit |
|---|---|---|---|---|
| A qwen2.5:3b-instruct-q4_K_M | 2.4 GB | **100% GPU** | 4096 | ✅ |
| B gemma3:4b-it-q4_K_M | 4.3 GB | **100% GPU** | 4096 | ✅ |
| C qwen3:1.7b-q4_K_M | 1.9 GB | **100% GPU** | 4096 | ✅ |
| baseline qwen2.5:7b-q4_K_M | 5.4 GB | 11%/89% CPU/GPU | 4096 | ❌ split |

**핵심 시사**: 3종 모두 GPU에 fully fit. baseline의 11% CPU 레이어 비용(추론 30~45s)이 본 PoC 후보군에서 사라짐. GPU 다운사이즈가 속도/안정성 확보의 정답임이 사전 점검 단계에서 이미 확인.

## Phase 1: 옵션 A — qwen2.5:3b-instruct-q4_K_M

### 측정 결과

| 항목 | 값 |
|---|---|
| LLM warm p50 | 5807 ms |
| LLM warm p95 | 6983 ms |
| STT p50 | 4468 ms |
| total 비중 | STT 43.4% / LLM 56.6% |
| action mapping (fixture 30건) | **25/30 = 83.3%** |
| target / arm / destination | 30/30 / 30/30 / 30/30 = 100% |
| 한국어 누설 (실측 11 + fixture 30) | 0 / 0 |
| OOM/크래시 | 0 |
| 적재 검증 시간 | 166.3s (≈5.5s/건) |

### 실패 6건 (모두 enum 내 잘못 매핑, schema 위반 0건)

- `uc1` 수건 걷어줘: uncover → cover
- `uc2` 키보드 다시 꺼내줘: uncover → pick_and_place
- `hm2` 팔 접어줘: home → fold_towel
- `sp3` 그거 치워: speak_only → pick_and_place
- `wh2` 안녕: wave_hand → speak_only

### 평가

prompt_v3가 qwen2.5 패밀리 기준으로 튜닝됐기 때문에 호환성 우수. 정확도 우위가 핵심 강점이지만 속도 KPI(p50 ≤3s) 미달.

## Phase 2: 옵션 B — gemma3:4b-it-q4_K_M

### 측정 결과

| 항목 | 값 |
|---|---|
| LLM warm p50 | 8555 ms |
| LLM warm p95 | 9241 ms |
| STT p50 | 4870 ms |
| total 비중 | STT 36.3% / LLM 63.7% |
| action mapping (fixture 30건) | **17/30 = 56.7%** |
| 한국어 누설 (실측 11 + fixture 30) | 0 / 0 |
| OOM/크래시 | 0 |

### 실패 13건

push 0/2, mount 0/2, tap 0/2, uncover 0/2, fold_towel 1/2, mode_switch 3/4. 대부분 `pick_and_place`로 잘못 매핑되는 default fallback 패턴. mode_switch 1건은 destination 매핑 자체 실패(`넷플릭스 볼래` → `speak_only, dest=None`).

### 평가

capacity가 큼에도 prompt_v3와 호환성 회귀. **한국어 누설 0건**으로 출력 정합성 자체는 우수하나 instruction following이 qwen2.5 패밀리만큼 강하지 않음. 속도도 가장 느림. **후보 탈락**.

## Phase 3: 옵션 C — qwen3:1.7b-q4_K_M (원본, think 미지정)

### 측정 결과

| 항목 | 값 |
|---|---|
| LLM warm p50 | 4253 ms (전부 fallback) |
| action mapping (fixture 30건) | **5/30 = 16.7%** |
| fallback 비율 (실측 + fixture) | **100% (10/10 + 30/30)** |
| schema valid | 0% |
| 한국어 누설 | 0 / 0 (단, fallback tts 영향이라 무의미) |
| OOM/크래시 | 0 |

### 핵심 발견 — 100% fallback의 진짜 원인

`ollama show qwen3:1.7b-q4_K_M`에서 **Capabilities에 `thinking` 명시**. qwen3는 thinking-native 모델로, `<think>...</think>` 블록을 응답 앞에 생성. 그러나 `format=json` 환경에서 thinking 출력이 JSON 본문 영역을 침범 → ollama가 빈 content 반환 → OllamaReasoner의 schema validation 실패 → retry → FALLBACK_RESPONSE.

**Phase 3 결과만으로 후보 탈락 단정 직전 prompt 미적합 가능성 재검토 필요성 식별**(사용자 지적). Phase 3.5로 진행.

## Phase 3.5: 옵션 C' — qwen3:1.7b-q4_K_M + `--think false` 적합화

### 적합화 방법 후보 4종 사전 비교

같은 페이로드를 4가지 변형으로 직접 호출, raw content에 `<think>` 태그 사라지는지 검증:

| 시도 | content[:60] | total_ms |
|---|---|---|
| A 원본 (think 미지정) | `''` (빈 문자열) | 12.4s |
| B system + `/no_think` 토큰 | `''` (빈 문자열) | 7.7s |
| **C 페이로드 `think: false` 옵션** | `'{"action":"pick_and_place",...}'` | **2.2s** |
| D `/no_think` + `think: false` | C와 동일 | 2.2s |

**시도 C(페이로드 `think: false`) 채택**. system prompt에 `/no_think` 토큰 박는 사용자 plan §시도 1은 효과 없음 — qwen3 template의 `IsThinkSet=true` 분기가 user 메시지 끝에 `/no_think` 자동 주입하는 메커니즘이라 system에 박은 토큰은 무시됨. **API 페이로드의 `think: false` 필드 명시가 유일한 정답**.

### 코드 변경 (운영 동작 0 영향)

`OllamaReasoner.reason()` + `test_action_mapping baseline` + `realtime_bench`에 `think: bool | None = None` 인자 + `--think {default,false,true}` CLI 플래그 추가. 기본값 `default` = 페이로드에 think 키 미주입 = 운영 호출 동작 100% 동일.

검증:
```
build_payload(no think arg) → 페이로드에 think 키 없음 ✅
OllamaReasoner.reason think default = None ✅
운영 호출(인자 미지정) → 페이로드 0 변화 ✅
```

### 측정 결과

| 항목 | Phase 3 (think 미지정) | Phase 3.5 (think: false) |
|---|---|---|
| LLM warm p50 | 4253 ms | **2407 ms** |
| LLM warm p95 | 4298 ms | 4802 ms |
| STT p50 | 4276 ms | 4090 ms |
| total p50 | 8540 ms | 6739 ms |
| total 비중 | STT 67% / LLM 33% | **STT 59.5% / LLM 40.4%** |
| action mapping | 5/30 = 16.7% | **24/30 = 80.0%** |
| fallback 비율 | 100% | **0%** |
| schema valid | 0% | **100%** |
| 한국어 누설 | 0/0 (의미 없음) | 0/0 (실 검증) |

### 실패 6건 (Phase 3 25건에서 76% 감소)

- `tp1` autonomous tap → mode_switch
- `uc2` 키보드 다시 꺼내줘 → wave_hand
- `pr2` 물 좀 따라줄래 → pick_and_place
- `hm2` 팔 접어줘 → wave_hand
- `sp5` autonomous speak_only → mode_switch
- `ft2` 수건 좀 접어줄래 → cover

mode_switch는 0/4 → **4/4** 완전 회복. 다른 패밀리에서 destination enum 강제가 약했던 영역이 적합화 후 안정.

### Phase 3.5의 의의

Phase 3 결과만(100% fallback)으로 "qwen3:1.7b 운영 불가" 판단 직전이었음. 사용자 지적("능력 부족이 아니라 prompt-모델 호환성 결함 가능성")으로 재검토 → 페이로드 옵션 4종 비교 측정 → 시도 C가 유일한 정답이라는 가설을 측정으로 검증 → 7/7 KPI 통과 후보 식별.

**측정 + 가설 검증이 결정을 바꾸는 사례**. Phase 3에서 멈췄다면 A(qwen2.5:3b, 5/7 통과) 차선책으로 종결했을 것.

## 종합 비교 (의사결정 매트릭스)

| KPI | 기준 | A: qwen2.5:3b | B: gemma3:4b | C: qwen3:1.7b 원본 | **C': qwen3:1.7b think:false** | baseline 7b |
|---|---|---|---|---|---|---|
| GPU 적재 | 100% | 100% ✅ | 100% ✅ | 100% ✅ | **100% ✅** | 89% (split) |
| LLM warm p50 | ≤ 3.0s | 5.8s ❌ | 8.5s ❌ | 4.3s ❌ (fallback) | **2.4s ✅** | 39.6s |
| LLM warm p95 | ≤ 5.0s | 7.0s ❌ | 9.2s ❌ | 4.3s ⚠️ (fallback) | **4.8s ✅** | 44.5s |
| OOM (10회) | 0건 | 0 ✅ | 0 ✅ | 0 ✅ | **0 ✅** | 0 (warm) |
| 누설 실측 | 0건 | 0 ✅ | 0 ✅ | 0 ✅ (fallback) | **0 ✅** | 0 |
| 누설 fixture | 0건 | 0 ✅ | 0 ✅ | 0 ✅ (fallback) | **0 ✅** | 0 |
| action mapping | ≥ 75% | 83.3% ✅ | 56.7% ❌ | 16.7% ❌ | **80.0% ✅** | 90% |
| **합격 합계** | 7/7 | **5/7** | 4/7 | 4/7 (사실상 운영 불가) | **7/7** | (참조용) |

## 권장 모델 — C' (qwen3:1.7b-q4_K_M, --think false)

### 사유 (사용자 plan §A vs C' 의사결정 가이드 적용)

C' 채택 조건 3개 모두 충족:
- p50 ≤ 4s: **2.4s** ✅
- accuracy ≥ 78% (-5%p 허용): **80.0%** ✅
- 적합화가 운영 적용 가능한 수준: 페이로드 한 줄 옵션 (default 미주입 시 운영 동작 0 영향) ✅

### 차순위: A (qwen2.5:3b)

- 정확도 우위: 83.3% (C' 80.0% 대비 +3.3%p)
- 속도 열위: 5.8s (C' 2.4s 대비 −3.4s)
- prompt 호환성 우위: default 동작 (C'는 `--think false` 명시 필요)

정확도 +3.3%p 우위(83.3% vs 80.0%)는 30건 fixture 기준 noise 범위(±2~3%p) 내일 가능성이 높음. **7/7 vs 5/7 KPI 합격 차이가 더 결정적 신호**. 타이브레이커 정확도→속도 조합에서 사용자 기준선(78%)을 통과한 시점부터 속도 우위가 결정 신호. C' 80%는 기준 통과, 속도는 2배 이상 빠름 → C' 1순위 권고.

### 후보 탈락

- **B gemma3:4b**: 정확도 56.7%로 KPI 미달 + 속도도 가장 느림. 한국어 출력 정합성 자체는 우수하나 prompt_v3 호환성 회귀가 결정적.
- **C 원본 (think 미지정)**: schema validation 0%로 운영 불가. 적합화 후 C'로 부활.

## STT 비중 변화 시그널 (후속 티켓 발행 근거)

C' 채택 시 LLM 추론이 자릿수로 줄어들면서 STT가 새 병목으로 부상.

| 측정 | total 평균 | STT 비중 | LLM 비중 |
|---|---|---|---|
| baseline 7b (S14P31D101-301) | ~45.2s | 14.2% | 85.8% |
| **C' qwen3:1.7b think:false** | **~7.1s** | **59.5%** | 40.4% |

> C' 채택 시 STT가 새로운 1순위 병목으로 부상.
> 절대값(STT ~4.5s)은 변하지 않았으나 total 대비 비중이 4배 상승하여
> 사용자 체감 지연의 주범으로 위치 변경.
> S14P31D101-301 보고서의 "LLM 해결 후 STT 재측정 권장" 트리거 발동.

**시사**: C' 채택 후 STT(faster-whisper small int8 CPU, p50 4.0s)가 e2e 응답 시간의 60%를 차지. STT 정확도 별개 결함(S14P31D101-301: 일치 0/10, "멈춰" 인식 실패 = E-Stop 안전 깨짐)도 동시 표면화. **STT 후속 티켓이 권장 모델 채택 후 실효 1순위**가 됨.

후보 방향:
- STT GPU 경로 (Whisper-TRT / whisper.cpp Jetson CUDA)
- 한국어 fine-tuned Whisper 가중치
- Sherpa-ONNX 자연어 모드 (146 Zipformer 부적합 결과 대비 성능 분리 필요)
- (원래 아키텍처) STT 1호기 이전 — 1호기 도착 시점 의존

## Phase 5 트리거

C' 채택 결정 시 운영 활성화 작업:

- **변경 위치**: 운영 OllamaReasoner 호출부 (정확한 위치는 별도 plan에서 grep). 후보: `embedded/llm/reason.py` `OllamaReasoner.__init__` / `reason()` default 변경, 또는 호출 사이트(`embedded/pipeline/coordinator.py` 등)에서 `think=False` 명시
- **변경 폭**: 1~3줄 (호출부에 `think=False` 명시 또는 OllamaReasoner __init__ default 설정)
- **운영 동작 영향**: think 인자가 None → False로 변경되는 부분만 영향. qwen2.5:7b 시점엔 think 필드 자체를 무시하므로 실제 동작 변경은 모델 교체 시점부터.
- **선행 조건**: ollama 모델 식별자 변경 (qwen2.5:7b → qwen3:1.7b)
- **검증**: 본 PoC의 Phase 3.5 결과(7/7 통과)로 사전 검증 완료, 운영 적용 후 e2e 1회 시연 동작 확인만 필요
- **별도 plan**: Phase 5 티켓 발행 시점에 작성

## 부록

### 측정 jsonl 경로 (gitignored — 통계 표만 본문 반영)

- `embedded/benchmarks/results/realtime_20260430_104134_warm_qwen25-3b.jsonl`
- `embedded/benchmarks/results/realtime_20260430_131640_warm_gemma3-4b.jsonl`
- `embedded/benchmarks/results/realtime_20260430_133409_warm_qwen3-17b.jsonl`
- `embedded/benchmarks/results/realtime_20260430_142736_warm_qwen3-17b-thinkfalse.jsonl`

### 검증 하네스 결과 JSON 경로 (gitignored)

- `embedded/llm/test/results/302_action_mapping_qwen25-3b.json` (저장 실패, log 경유)
- `embedded/llm/test/results/302_action_mapping_gemma3-4b.json`
- `embedded/llm/test/results/302_action_mapping_qwen3-17b.json`
- `embedded/llm/test/results/302_action_mapping_qwen3-17b-thinkfalse.json`

### 부수 발견 (별도 chore 티켓 후보)

- **`realtime_bench` 라벨 입력 UnicodeDecodeError**: Phase 3 9·10 발화 라벨 입력 중 한글 multi-byte 잘림. Phase 3.5에선 재발 안 함. 근본 fix 후보.

## 변경 파일 (본 PoC MR 대상)

| 파일 | 변경 | 이유 |
|---|---|---|
| `embedded/llm/reason.py` | `OllamaReasoner.reason()` think 인자 추가 | 측정용 적합화, default None |
| `embedded/llm/test_action_mapping.py` | `--think` CLI 인자 + reason() 전달 | 측정 도구 |
| `embedded/benchmarks/realtime_bench.py` | `--think` CLI + build_payload 등 4 경로 전달 | 측정 도구 |
| `embedded/.gitignore` | `embedded/llm/test/results/` 추가 | 측정 산출물 격리 |
| `embedded/docs/302_LLM_경량모델_PoC.md` | 신규 (본 보고서) | PoC 결과 |

## Lessons Learned

### em 통합 브랜치 직접 작업 정정 (2026-04-30)

Phase 3.5 직전 코드 수정 3건이 em 통합 브랜치에서 직접 진행됨. 사용자 지적으로 정정 — `git stash` → 새 feature 브랜치(`S14P31D101-302-feat-llm-think-em`) 분기 → `stash pop`으로 변경 보존하며 이전. commit 0건이라 시나리오 A로 깔끔히 처리. `tasks/lessons.md`에 패턴 추가 — *"em / fe / be 통합 브랜치 직접 작업 금지, plan 작성 시 코드 수정 1줄이라도 있으면 브랜치 분기 단계 필수 명시"*.

### Phase 3 → 3.5 가설 검증 사례

본문 §Phase 3.5의 의의 참조. 100% fallback 결과만으로 후보 탈락 단정 직전 사용자가 "능력 부족이 아니라 prompt-모델 호환성 결함"이라는 대안 가설 제시 → 페이로드 옵션 4종 비교 측정으로 검증 → 7/7 통과 후보 발굴. **결정을 바꾼 측정+가설 검증 사례**.
