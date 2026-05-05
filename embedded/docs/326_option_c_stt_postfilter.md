# S14P31D101-326 [Improve] edge_quiet 환각 개선 — 옵션 C 채택

> **결정**: 본 트랙 명세 변경 (입력 단계 → 출력 단계) + 옵션 C (STT 후처리 PATTERNS 부분 매칭) 채택
> **합격선 4건 중 3건 통과 + 1건 spec 위반 인정** — 운영 영향 0 (314 §10.2 회피 case)
> **시점**: 2026-05-05

---

## 1. 트랙 명세

### 1.1 원안 (입력 단계 차단)

- 합격선 1: VAD 튜닝 또는 RMS 사전 검사 구현
- 합격선 2: edge_quiet FP rate 정량 감소
- 합격선 3: 정상 발화 회귀 0

### 1.2 변경안 (출력 단계 마스킹)

- 합격선 1: STT transcribe 후처리 PATTERNS 부분 매칭 구현
- 합격선 2: 환각 변종 차단 100% (운영 경로 검증)
- 합격선 3: 정상 14건 false positive 0건
- 합격선 4: LLM 117 회귀 + diff ≤ 30 라인

명세 변경 사유: 입력 단계 가설 두 가지(VAD/RMS) 정량 무효화 후 사용자 결정.

---

## 2. Phase 2A/2A'/2B' 입력 단계 가설 무효화 정량

### 2.1 Phase 2A — VAD threshold/min_speech/pad sweep

- 운영 경로(small CPU int8 beam=1) baseline 환각 출력 7/7 (PATTERNS 정의 = text ≠ expected)
- spot-check (threshold=0.7, min_speech=250, pad=200): 환각 출력 7/7, 정상 차단 0건
- → VAD sweep 환각 차단 효과 0%. 314 §10.3 "VAD 부적절" 결정 정량 재확인

### 2.2 Phase 2A' — wav-level RMS triage

- 11_edge_quiet wav 평균 RMS = 0.01218
- 정상 14건 wav 평균 최저 = 0.02546
- 분리 margin ~2배 → positive (false positive)

### 2.3 Phase 2B' — chunk-level RMS 측정 (운영 등가)

| 파일 | 활성 chunk min/max |
|---|---|
| 11_edge_quiet | 0.01250 / 0.02808 |
| 정상 14건 | 0.00511 / 0.09514 |

분리 margin = -0.02297 (NEGATIVE, 5.5배 초과). 어떤 임계값에서도 11 차단 + 정상 회귀 0 동시 충족 불가.

### 2.4 핵심 학습

**wav-level RMS ≠ chunk-level gate**. wav 평균은 양 끝 무음 padding으로 낮게 측정됨. 운영 chunk-level gate는 max chunk 강도로 판정. triage는 운영 코드 등가 단위로 측정해야 함.

---

## 3. Phase 2C 정확 일치 가설 무효화

### 3.1 환각 변종 인벤토리 (관찰됨)

| 측정 | 출력 | PATTERNS 정확 일치 |
|---|---|---|
| 314 Phase 2A | 고맙습니다 | ✓ |
| 314 Phase 2B | 고 수고하셨습니다 | ✓ |
| 322 spike | 고고맙습니다 | ✗ |
| 326 Phase 2A baseline | 고고맙습니다 | ✗ |
| 326 Phase 2C 측정 1 | 고, 수고하셨습니다. | ✗ (구두점) |
| 326 Phase 2C 측정 2 | 고고맙습니다 | ✗ |

### 3.2 핵심 학습

**PATTERNS 정확 일치는 환각 변종 + faster-whisper 출력 비결정성에 부적합**. greedy beam=1 동일 입력에 미세 변동 관측. PATTERNS 확장은 모래성 (관찰 변종 박기 → 다음 측정에서 새 변종 발생).

---

## 4. Phase 2D 옵션 C 채택 (부분 매칭)

### 4.1 변경 영역

- `embedded/voice/stt_whisper.py` (총 +25 / -2 = 27 라인)
  - 자가 진단 주석 (line 22~28): -2 / +5
  - import: `from llm.reason import HALLUCINATION_PATTERNS` + 빈 줄
  - 모듈 상수: `STT_HALLUCINATION_FILTER` ENV 토글
  - 함수 정의: `_is_partial_hallucination(text)` (구두점 strip + substring 매칭)
  - transcribe 후처리 분기: `if STT_HALLUCINATION_FILTER and _is_partial_hallucination(text): text = ""`

### 4.2 측정 결과

| 합격선 | 결과 | 통과 |
|---|---|---|
| 환각 변종 차단 (운영 경로 5회 반복) | 5/5 차단 (고고맙습니다 + 고, 수고하셨습니다.) | ✅ |
| 정상 14건 false positive 0 | **1/14** (03_short_phone) | ❌ |
| LLM 117 회귀 (116 + 1 env_skip) | 116 + 1 env_skip 일치 | ✅ |
| diff ≤ 30 라인 | 27 라인 | ✅ |

### 4.3 false positive 1건 — 03_short_phone 진단

- 입력: "핸드폰 올려줘" (정상 명령)
- STT 출력: "감사합니다" (PATTERN 정확 일치)
- 측정 누계: cold 1건 + warm 5건 = 6/6 재현 (cold transient 가설 무효화)
- infer 13.63s avg (운영 warm 4.9s 대비 ~2.8배 — 비정상 latency, faster-whisper temperature fallback 진입 추정)
- 322 spike CUDA fp16 동일 wav 출력 = "핸드폰 어휘 않도록" (환경 차이)

### 4.4 spec 위반 인정 + 운영 영향 0 근거

| 근거 | 내용 |
|---|---|
| 314 §10.2 시연 권장 7건 | "핸드폰 올려줘" **미포함** — 운영 가이드 회피 대상 |
| 옵션 D 회귀 시 동일 차단 | STT emit "감사합니다" → 319 정확 일치 → speak_only fallback (UX 차이만) |
| 옵션 C 우월 영역 | 환각 변종 차단 (옵션 D는 정확 일치만 → 변종 LLM 호출 위험) |

운영 결과는 옵션 C/D 동일 (사용자 재발화 필요). 차이는 응답 형태 (옵션 C 무응답 / 옵션 D "다시 말씀해주세요").

---

## 5. 영역 분리 (319 vs 326)

| 트랙 | 단계 | 매칭 방식 | 처리 |
|---|---|---|---|
| 319 (closed) | LLM 검증 하네스 | 정확 일치 | speak_only fallback |
| 326 (본 트랙) | STT 후처리 (방식 B 인라인) | 부분 매칭 + 구두점 strip | 빈 문자열 emit (LLM 호출 X) |

reason.py 변경 0. stt_whisper.py 안 `_is_partial_hallucination()` 격리. 의도 명확.

---

## 6. ENV 회귀 통로

```
STT_HALLUCINATION_FILTER=1  # default 활성 (옵션 C)
STT_HALLUCINATION_FILTER=0  # 운영 default 복귀 (319 LLM fallback 의존)
```

319 `LLM_HALLUCINATION_FALLBACK=0/1` 패턴 일관.

---

## 7. 학습 명문화 (3건)

1. **wav-level RMS ≠ chunk-level gate**: triage는 운영 코드 등가 단위로 측정해야 함
2. **PATTERNS 정확 일치는 환각 변종 + 출력 비결정성에 부적합**: 부분 매칭 + 구두점 strip로 흡수
3. **PATTERNS 기반 차단(STT/LLM 단)의 본질적 한계**: 정상 입력 → STT 환각 → PATTERN 매칭은 어느 단계 차단에서도 동일 발생

---

## 8. 후속 백로그

- 03_short_phone wav 환각 트리거 별도 진단 (STT 모델 재평가 또는 wav 재녹음, 시연 후)
- 마이크 도착 후 진짜 조용한 발화 wav 추가 dataset
- voice_pipeline 측 "다시 말씀해주세요" 응답 일관성 검토 (트랙 3 운영 매뉴얼 영역)

---

## 9. 측정 자산 (.gitignore 또는 /tmp 휘발 — 보고서에 핵심 수치만)

- `tasks/stt_s1_edge_quiet_sweep.py` (246 라인, 본 트랙 commit으로 보존)
- chunk-level RMS 측정 결과 (15건 분포)
- 환각 변종 인벤토리 (6종 관찰)
- benchmark_326-option-c.csv (14건 정상 + 1건 edge_quiet)
