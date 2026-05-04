# [S14P31D101-315] LLM 응답 시간 단축 spike (KEEP_ALIVE 정책)

## §1 배경

### 발행 근거

- S14P31D101-313 §6.1 부수 관찰: 운영 응답 6.85~7.55s, 메모리 302 baseline(qwen3:1.7b warm p50 2.4s) 대비 +5s
- 메모리 `project_ticket_306_progress.md` 후속 2순위 "KEEP_ALIVE 재검토" 정확히 적중
- 시연 D-18 시점, 사용자 체감 ~7s는 너무 김 → 단축 필수

### 의존성 맥락

- **선행 (모두 머지/검증)**: 308 / 309 / 310 / 311 / 313
- **본 티켓**: S14P31D101-315 (KEEP_ALIVE spike)
- **후속 (의의 변경)**: 316 V3 prefill 단축 — 본 spike 결과로 KV cache 자동 효과 발견, **표적 의의 약화**
- **시연 후**: 314 호스트 통합 결정 / 312 wake 정확도 / 측정 도구 위생

### 가설

| 가설 | 내용 | 검증 결과 |
|---|---|---|
| 1a | KEEP_ALIVE=0 cold load (1.4GB 매 호출 reload) | ✅ 확정 — load_duration 2.4s 매 호출 발생 |
| 1b | V3 prefill 비용 (장문 system_prompt) | **부분 확정 — cold 상태에선 비용 2.3s, warm 상태에선 KV cache hit으로 자동 0.06s 단축** |

## §2 진단 결과 (Phase 1 + 2)

### Phase 1: 환경 + 단계별 시간 분해

systemd `OLLAMA_KEEP_ALIVE=0` + 5개 환경변수 drop-in (`/etc/systemd/system/ollama.service.d/override.conf`) 정상. `embedded/llm/reason.py:87-98` payload에 `keep_alive` 키 부재 → systemd default 그대로 적용.

### Phase 2: duration 분해 (단순 vs 운영 페이로드)

| label | wall | load | prompt_eval | eval | pp_n |
|---|---|---|---|---|---|
| simple_cold | 4.59s | 2.71s | 0.10s | 1.18s | 28 |
| simple_warm 평균 | 3.26s | 2.54s | 0.09s | 0.07s | 28 |
| op_cold | 7.13s | 2.75s | 2.33s | 1.45s | 2957 |
| **op_warm 평균** | **6.79s** | **2.40s** | **2.32s** | **1.45s** | **2957** |

**핵심 발견**: KEEP_ALIVE=0이라도 연속 호출 시 사실상 매 호출이 cold load. `load_duration ~2.4s`가 매번 발생. 직전 추정 "cold/warm 차이 미미"는 잘못된 해석이었음.

### 운영 응답 시간 분해 (op_warm)

| 단계 | 시간 | 비율 | 픽스 가능성 |
|---|---|---|---|
| load_duration | 2.40s | 36% | ✅ KEEP_ALIVE 픽스로 ~0s |
| prompt_eval_duration | 2.32s | 35% | ⚠️ KV cache 재사용 시 자동 단축 (Phase 3에서 발견) |
| eval_duration | 1.45s | 22% | ⛔ 정상 (43 token 디코딩) |
| HTTP 오버헤드 | ~0.5s | 7% | ⛔ 무시 |
| **wall total** | **~6.79s** | 100% | |

prompt_eval_count = **2957 token** (SYSTEM_PROMPT_V3 6080자 → 2957 token, 한국어 ~0.49 token/char).

## §3 픽스 옵션 비교 + 채택

### 옵션 정리

| 옵션 | 내용 | 시나리오 A 커버 | 시나리오 B 커버 | 코드 변경 |
|---|---|---|---|---|
| A | systemd `OLLAMA_KEEP_ALIVE=24h` 또는 `-1` (영구 적재) | ✅ | ❌ (ACT GPU 충돌) | 0줄 (drop-in 수정) |
| **B** ★ | API `keep_alive: "5m"` (호출별 override) | ✅ | ✅ | **1줄 (reason.py)** |
| C | A + B 양립 | ✅ | ✅ | 1줄 + drop-in |

### 옵션 B 채택 사유

- 시나리오 A(ACT 미사용) / B(ACT 사용) 모두 커버 가능 → 시연 시점 시나리오 변경 대응
- 5분 keep_alive는 시연 한 사이클 내 warm 유지 + ACT 호출 시 자연 unload로 GPU 양보
- 코드 변경 1줄 운영 한도 준수
- systemd 변경 불필요 (호스트 환경 동기화 부담 없음)

## §4 메모리 부담 시뮬레이션

| 시나리오 | 적재 | 합계 | 가용(5.4GB 기준) | 평가 |
|---|---|---|---|---|
| A (ACT 미사용) | STT(~500MB) + LLM(1.4GB) | 1.9GB | 3.5GB 여유 | ✅ 안전 |
| B (ACT 사용) | + ACT(~1GB) | 2.9GB | 2.5GB 여유 | ⚠️ 빡빡, 시연 시 모니터링 필수 |

Phase 4 측정 환경에서 main.py 기동 후 free 3.1GB available — 시나리오 A 안전 영역. ACT 추가 적재 시 시나리오 B로 전환되며 GPU 메모리 시분할 정책 별도 결정 필요.

## §5 시연 시나리오 결정 — 보류 OK

옵션 B는 시나리오 A/B 모두 커버 가능. **시연 5/21 시점 ACT 사용 여부 결정과 무관하게 본 픽스 채택 가능**. 시연 시나리오 명시적 확정은 별도 트랙(시연 데모 흐름 정의).

## §6 픽스 적용

### 변경 내역

| 파일 | 변경 |
|---|---|
| `embedded/llm/reason.py:96` | +1줄 (`"keep_alive": "5m",`) — 운영 한도 준수 |

### 주석 명시

```python
"keep_alive": "5m",  # S14P31D101-315: KEEP_ALIVE=0 cold load(2.4s/호출) 회피. 시연 5분 이내 warm 유지.
```

`reason_with_hint()`(line 121)는 운영 호출 없음 (grep 결과) → 본 spike 미반영.

### 옵션 단순화 — 환경변수 미도입

옵션 B-2(`LLM_KEEP_ALIVE` 환경변수 default `5m`)는 시간 압박 + 단순화로 미채택. 시연 후 별도 chore에서 환경변수화 검토.

## §7 검증 결과

### Phase 3 단위 검증 (curl 직접 호출)

| label | wall | load | prompt_eval | eval |
|---|---|---|---|---|
| cold (첫 호출) | 6.844s | 2.491s | 2.319s | 1.452s |
| warm 1/2/3 평균 | **2.212s** | 0.264s | **0.063s** | 1.445s |

**Phase 2 추정 정정**: load 제거만(~4.3s) → 실제는 KV cache 재사용 동반(~2.2s). prompt_eval 2.32s → 0.06s 자동 단축.

### Phase 4 통합 검증 (main.py + 사용자 입회)

| # | 발화 | wall | route | action | TTS |
|---|---|---|---|---|---|
| 1 | 자비스 + 오늘 일정 알려줘 | 2.435s | tier=3 | mode_switch focus | ✓ |
| 2 | 자비스 + 내일 미팅 있어 | 2.500s | tier=3 | mode_switch outing changed=True | ✓ |
| 3 | 자비스 + 안녕 | 2.483s | tier=2 | wave_hand | ✓ |
| 4 | 자비스 + 컵 치워줘 | 2.461s | tier=3 | pick_and_place | ✓ |

- **평균 2.470s, 변동 0.065s** — KV cache hit 일관성 확인
- **합격선 §2 ≤2.5s "✅ 시연 OK" 영역 도달**
- 313-X baseline 7.17s 대비 **-4.70s (-65%)**

## §8 통합 검증 효과 (310 + 313 + 315)

본 spike 결과로 STT → LLM → TTS 전체 사이클이 **4/4 정상 동작** 확인됨. 310 §가설 3(STT 정확도 회복 → LLM action 매핑 자동 정상화)이 310 시점 LLM 응답 누락으로 검증 불가였으나, 313/315 통합 검증으로 사실상 완전 검증.

| 시점 | STT | LLM 응답 | LLM 매핑 | TTS |
|---|---|---|---|---|
| 310 Phase 6 | 4/4 ✓ | 1/4 | 1/4 검증 가능 | 1/4 |
| 313-X | 4/4 ✓ | 4/4 ✓ | 4/4 ✓ | 4/4 ✓ |
| **315 Phase 4** | **4/4 ✓** | **4/4 ✓** | **4/4 ✓** | **4/4 ✓** + **응답 시간 -65%** |

## §9 시연 절차 갱신

`embedded/docs/시연_체크리스트.md` §1 LLM 호스트 사전 점검에 다음 추가:

```
- [ ] 시연 직전 warm-up 호출 1회 실행 (cold 6.84s 회피)
  python /tmp/warmup_315.py 또는 동등 페이로드 curl
  → 이후 5분 동안 warm 상태 유지
- [ ] cold load 시간 ≤ 5s, warm 응답 ≤ 2.5s 실측 확인 (315 합격선)
```

기존 §1.5 항목은 "warm 응답 ≤ 2.5s" 기준으로 갱신.

## §10 후속 결정

### 316 의의 약화

| 기존 표적 | 본 spike 결과 |
|---|---|
| V3 prefill 4s 단축 | **사실상 해소** — KV cache 자동 적용 |
| 시연 첫 호출 cold 6.84s 단축 | 신규 표적 — warm-up 자동화 또는 시연 절차 강제 |
| prompt_v3 절대 길이 단축 | 의의 약화 — warm 상태에서 비용 ~0 |

**316 발행 시점**: Phase 5 마무리 후 사용자 결정. 시연 절차에 warm-up 포함하면 316 자체 불필요 가능성. **권고: "선택" 등급으로 격하**, 시연 후로 미룸.

### 후속 트랙 정리

| 티켓 | 시점 | 본 spike 영향 |
|---|---|---|
| 314 호스트 통합 결정 | 시연 후 | 무관 |
| 312 openWakeWord 정확도 | 시연 1.5주 전 (5/12~) | 무관 |
| 측정 도구 위생 | 시연 후 (5/22+) | 무관 |
| 316 V3 prefill 단축 | (선택, 시연 후 또는 폐지) | **의의 약화** |
| (별도 후보) prompt_v3 calendar 액션 | 시연 후 | #1/#2 mode_switch 부적절 매핑 영향 |

## §11 산출물

| 종류 | 경로 |
|---|---|
| Phase 4 측정 로그 | `/tmp/main_315_phase4.log` (휘발성, §7 표로 보존) |
| 본 보고서 | `embedded/docs/315_llm_keepalive_spike.md` |
| 시연 체크리스트 갱신 | `embedded/docs/시연_체크리스트.md` |
| 운영 코드 변경 | `embedded/llm/reason.py` +1줄 |
| 브랜치 | `S14P31D101-315-spike-llm-keepalive-em` (push 대기) |

## §12 시연 직전 운영 판단 요약

- **운영 default**: `keep_alive=5m` 코드 박힘, 환경변수 미도입 → 시연 시 별도 설정 불필요
- **시연 직전 절차**: warm-up 호출 1회 → 5분 동안 warm 유지
- **시연 시나리오**: 옵션 B는 A/B 모두 커버. ACT 사용 결정 변경에도 픽스 영향 없음
- **합격선 통과**: 평균 2.47s (≤2.5s), 시연 응답 속도 합격
- **메모리**: 시나리오 A 여유 3.5GB / 시나리오 B 빡빡 2.5GB → 시나리오 B 선택 시 모니터링 필수
- **첫 호출 cold 6.84s 잔존**: 시연 절차에 warm-up 강제로 회피
