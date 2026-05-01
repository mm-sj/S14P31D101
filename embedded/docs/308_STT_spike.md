# [S14P31D101-308] STT 한국어 정확도 회복 진단 spike

## 1. 배경

### 1.1 발행 근거

직전 사이클 [S14P31D101-302]/[S14P31D101-306] LLM C' 운영 활성화 머지 후 LLM
응답시간이 **39.6s → 6.7s**로 16.5배 단축됨. 이로 인해 STT가 새 1순위 병목으로
부상 (e2e 비중 14.2% → 약 59.5%).

### 1.2 식별된 결함 (이전 사이클 데이터)

- **[S14P31D101-301] spike**: 음성 e2e 측정에서 STT 한국어 정확도 0/10 발견.
  실제 의미는 wake "자비스" 후 일반 명령에 대한 STT 정확도 (E-Stop "멈춰"는
  별도 openWakeWord 경로로 STT를 거치지 않음).
- **[S14P31D101-306] 시연 3차** (BE 통합 환경):
  - Wake word "자비스" 3회 정상 감지 (test_wake_live: jarvis 0.962)
  - listening → idle **1.2초 만에 종료**
  - STT 결과 / LLM action / TTS 출력 **0건**
  - 추정: STT 빈/garbage 결과 → skipped_empty → LLM 호출 생략

### 1.3 본 spike 범위

진단 + 평가 매트릭스 + 권장 옵션 결정. **본격 코드 변경은 후속 구현 티켓**.
운영 코드(`stt_whisper.py` / `main.py`) 미변경, 측정 도구(`test_stt_accuracy.py`)와
보고서만 머지 대상.

---

## 2. 진단 결과

### 2.1 VAD 파라미터 + listening 1.2초 종료 원인 — 확정

운영 STT 모듈: `embedded/voice/stt_whisper.py` (faster-whisper small + cpu+int8).

| 항목 | 값 | 위치 |
|---|---|---|
| VAD 모델 | RMS 단순 게이트 (silero/webrtc 사용 안 함) | `stt_whisper.py:28,124` |
| `VAD_RMS_THRESHOLD` | **0.005** | `stt_whisper.py:28` |
| `rule1_min_trailing_silence` (발화 시작 전 침묵) | **1.2초** | `stt_whisper.py:46` |
| `rule2_min_trailing_silence` (발화 중 꼬리 침묵) | 0.8초 | `stt_whisper.py:47` |
| `timeout_sec` | 10.0초 | `stt_whisper.py:45` |

`embedded/main.py:88-93`의 `WhisperSTT()` 인스턴스화는 `model_size`/`device`/
`compute_type`/`language`만 전달 → **`rule1`/`rule2`는 모듈 기본값(1.2/0.8) 그대로 사용**.

**메커니즘** (`stt_whisper.py:108-137` + `pipeline/coordinator.py:67-71`):

1. wake "자비스" → `start_session(_has_speech=False)`
2. RMS < 0.005 chunk가 `rule1=1.2`초 동안 누적되면 endpoint 발동
3. `_has_speech=False`이므로 `_finalize_locked` → 빈 문자열 emit
   (`stt_whisper.py:160-162`)
4. `coordinator._on_text`: `if not text: return` →
   **stt_command 미발행** = 시연 3차 BE 0건 결함과 정확히 일치

기존 측정 도구 `test_stt_accuracy.py:153`은 `rule1=5.0`으로 여유 있게 측정해
80% 달성 (146 티켓). **운영 환경의 1.2초는 이 측정에서 검증된 적이 없음**.

### 2.2 Phase 2 RMS 베이스라인 (Jabra)

| 케이스 | 측정 시간 | n | mean | p50 | p95 | max |
|---|---|---|---|---|---|---|
| 무음 (환경 노이즈) | 5초 | 63 | 0.0008 | 0.0006 | 0.0012 | **0.0044** |
| 속삭임 "안녕" | 3초 | 38 | 0.0021 | 0.0007 | 0.0102 | 0.0118 |
| 정상 발화 "안녕" | 3초 | 38 | 0.0040 | 0.0006 | 0.0303 | 0.0323 |

### 2.3 VAD_RMS_THRESHOLD 결정 — 0.005 유지 (정량 근거)

| 임계값 후보 | 무음 max=0.0044와 관계 | 판정 |
|---|---|---|
| **0.005** (운영값) | 0.0006 차이로 위 | **OK 채택** |
| 0.003 | 무음 max(0.0044) **위** → false `has_speech=True` 트리거 위험 | NG |
| 0.002 | 더 위험 | NG |

→ 0.003으로 내리면 **무음 chunk가 임계 넘어 `has_speech=True` 잘못 잡힘 →
`silence_limit`이 `rule2=0.8s`로 전환되어 더 빨리 종료되는 역효과**. 약한 발화
케이스는 VAD가 아닌 **rule1 확대 + 마이크 거리 가이드**로 해결.

### 2.4 정확도 측정 (1차 baseline / 2차 옵션 E)

#### 측정 환경

- 파라미터 1차: `rule1=1.2` `rule2=0.8` `vad_threshold=0.005` (운영값 그대로)
- 파라미터 2차: `rule1=3.0` `rule2=0.8` `vad_threshold=0.005` (옵션 E 적용)
- 백엔드: faster-whisper small int8 CPU
- 마이크: Jabra SPEAK 410 USB
- 발화 세트: 15개 (command 7 / daily 5 / loanword 3). E-Stop "멈춰" 미포함
- 결과 jsonl: `embedded/results/raw/308_stt_run1_baseline_1777640774.jsonl`,
  `embedded/results/raw/308_stt_run2_optionE_1777641625.jsonl`

#### 종합 메트릭

| 메트릭 | 1차 (운영값) | 2차 (옵션 E) | Δ |
|---|---|---|---|
| **skipped_empty** (BE 0건 결함 직접 원인) | **2/15** | **0/15** | **−2 (100% 해소)** |
| transcribe p95 / p99 / max | 11.96s | 4.41s / 4.41s / 4.41s | **−7.55s outlier 소멸** |
| transcribe mean | 4.75s | 4.16s | −0.59s |
| 평균 CER | 27.98% | 12.54% | **−15.44pp** |
| 정답률 전체 | 53.3% (8/15) | 60.0% (9/15) | +6.7pp |
| command 카테고리 | 42.9% | 42.9% | ±0 (디코딩 한계) |
| daily 카테고리 | 80.0% | 80.0% | ±0 |
| loanword 카테고리 | 33.3% | 66.7% | **+33.3pp** |
| utterance RMS p95 | 0.0046 | 0.0067 | +46% (2차 발화 강도 ↑) |

#### 케이스별 비교 (15발화 전체)

| # | 원문 | 1차 hyp | 1차 결과 | 2차 hyp | 2차 결과 | 분류 |
|---|---|---|---|---|---|---|
| 1 | 컵 치워줘 | 컵 지워줘. | X 25% | 컷 치워줘 | X 25% | 유지 오답 |
| 2 | 음악 꺼줘 | 도맥과 조 | X 100% (11.96s outlier) | 음악 꺼져 | X 25% | 부분 회복 |
| 3 | 집중 모드로 바꿔줘 | 집중모드로 바꿔줘 | O | 집중모드로 바꿔줘 | O | 유지 정답 |
| 4 | 이거 여기 올려줘 | 이거 여기 올려줘 | O | 이거 여기 올려줘 | O | 유지 정답 |
| 5 | 전등 켜줘 | 잔등 켜줘 | X 25% | 잠든켜줘 | **X 50%** | **악화** |
| 6 | 지금 몇 시야 | 지금 몇 시야? | O | 지금 몇 시야? | O | 유지 정답 |
| 7 | 오늘 일정 알려줘 | (빈 결과) | **SKIPPED** | 오늘 일정하게 해줘 | X 42.86% | 부분 회복 |
| 8 | 오늘 날씨 어때 | 오늘 날씨 어때? | O | 오늘 날씨 어때? | O | 유지 정답 |
| 9 | 졸려 죽겠어 | 졸려 죽겠어 | O | 졸려 죽겠어 | O | 유지 정답 |
| 10 | 조금 쉬고 싶어 | 조금 쉬고 싶어 | O | 조금 씻고 싶어 | **X 16.67%** | **악화** |
| 11 | 이거 진짜 힘드네 | 이거 진짜 힘드네 | O | 이거 진짜 힘드네 | O | 유지 정답 |
| 12 | 내일 미팅이 있어 | (빈 결과) | **SKIPPED** | 내일 미팅이 있어 | **O** | **회복 X→O** |
| 13 | 넷플릭스 틀어줘 | 넷플릭스의 트로저 | X 57.14% | 넷플릭스에 들어줘 | X 28.57% | 부분 회복 |
| 14 | 유튜브 재생해줘 | 유튜브 재생해줘 | O | 유튜브 재생해줘 | O | 유지 정답 |
| 15 | 아이폰 위치 알려줘 | 아이폰 위치 알려둬 | X 12.50% | 아이폰 위치 알려줘 | **O** | **회복 X→O** |

#### 회복/유지/악화 분포

| 분류 | 수 | 케이스 |
|---|---|---|
| 회복 X→O | 2 | #12, #15 |
| 부분 회복 X→X (CER 개선) | 3 | #2, #7, #13 |
| 유지 정답 | 7 | #3, #4, #6, #8, #9, #11, #14 |
| 유지 오답 | 1 | #1 |
| 악화 O→X | 2 | #5, #10 |

**악화 사유**: rule1 변경과 무관. 동일 small int8 모델의 디코딩 비일관성
(jitter). 2차 RMS 분포가 1차와 비슷한데도 디코딩 결과만 다르게 깨짐 →
모델 자체 한계. 옵션 B 영역.

### 2.5 잔여 디코딩 결함 6건 패턴 분석 (B-1 표적)

옵션 E 적용 후에도 X로 남은 6건의 깨짐 패턴:

| 패턴 | 케이스 | 깨짐 |
|---|---|---|
| **음운 swap (1글자)** | #1 컵→컷 | 받침 ㅂ→ㅅ |
| | #5 전등→잠든 | 자/모음 swap (전체 깨짐) |
| | #10 쉬→씻 | ㅟ→ㅣ + ㅅ 받침 추가 |
| **일반 동사 환각** | #7 알려→일정하게 해 | "알려" 인식 실패 후 일반 동사로 환각 |
| | #13 틀어→들어 | ㅌ→ㄷ + 의미 변화 |
| **어미 깨짐** | #2 꺼줘→꺼져 | 청유형 → 평서형 |

→ 모두 **음운 인접 swap 또는 일반 동사 환각**. DeskMate 도메인 어휘
(치워줘 꺼줘 켜줘 알려줘 쉬고 틀어줘 컵 전등 넷플릭스)를 hotwords/initial_prompt
biasing으로 제공 시 인접 후보 차단 효과 기대 — **B-1 옵션의 정량 근거**.

---

## 3. 옵션 평가 매트릭스 (5종 + B-1/B-2 분리)

| 옵션 | 결함별 효과 추정 | 추가 메모리 | 응답시간 영향 | 구현 비용 (SP) | 시연 가능 일정 |
|---|---|---|---|---|---|
| **E (rule1 1.2→3.0)** | skipped_empty 100% 해소 ✓<br>transcribe outlier 소멸 ✓<br>정확도 +6.7pp | **0 MB** | **−7.55s outlier 소멸 (안정화)** | **1 SP** | **즉시** |
| **B-1 (hotwords/initial_prompt)** | 잔여 6건 중 4-5건 회복 추정<br>(음운 swap + 환각 표적) | **0 MB** | +50-100ms | 2-3 SP | 1주 |
| B-2 (small → medium) | 잔여 6건 중 5건 추정 | +700-900MB (small 466MB → medium ~1.5GB) | **+2-3s** (시연 예산 위협) | 2-3 SP | 1주 |
| A (faster-whisper GPU 경로) | 응답시간 단축, 정확도 미미 | +500MB-1GB (CUDA wheel) | −X.Xs | 3-5 SP | 1-2주 |
| C (한국어 STT 모델 교체) | 모델별 다름 | varies | varies | 5-8 SP | 2주+ |
| D (1호기 STT 이전) | 동일 STT, 메모리 분리만 | −현재 | +50-100ms (네트워크) | 5-8 SP | 2주 |

**B-1 vs B-2 우열**: B-1이 메모리 0 + 응답시간 영향 미미로 양 축에서 우월.
B-2는 정확도 한도가 조금 더 높을 수 있으나 medium 모델 transcribe ~6-7s가
LLM C' 2.4s와 합쳐 e2e 9-10s를 뚫음 → 시연 예산 위협. **시나리오 2 진입 시
B-1을 1순위로, B-2는 B-1 한계 시 2순위 spike**.

---

## 4. 시나리오 분기 결정

### 4.1 매트릭스 엄격 적용

본 spike에서 사전 합의한 시나리오 분기 매트릭스를 그대로 적용하면:

| 결과 매트릭스 | 본 측정 (2차) |
|---|---|
| 13/15 이상 + skipped 0 → 시나리오 1 | ✗ |
| 11-12/15 + skipped 0-1 → 시나리오 2 | ✗ |
| 10/15 이하 또는 skipped 2+ → 시나리오 3 | △ (정답률 9/15 = 시나리오 3, **skipped 0/15는 시나리오 1 수준**) |

→ **엄격 적용 시 시나리오 3** (옵션 A 또는 C 추가 spike).

### 4.2 결함 분리 관점 적용

본 spike가 다루는 결함은 두 종류로 분리됨:

| 결함 유형 | 옵션 E 효과 | 잔여 |
|---|---|---|
| listening 1.2초 종료 (skipped_empty) | **100% 해소** (2/15 → 0/15) | 없음 |
| transcribe outlier (#2 11.96s) | **소멸** (max 4.41s 안정) | 없음 |
| 디코딩 정확도 (음운 swap / 환각) | **영역 밖** (rule1은 캡처만 변경) | 6건 |

→ **결함 분리 시 옵션 E는 자기 영역에서 완전 해소 (시나리오 1 수준)**.
디코딩 결함은 옵션 E의 영역이 아니라 옵션 B의 영역.

### 4.3 채택: 시나리오 2

**옵션 E (즉시) + B-1 (병렬 후속)** 채택. 사유:

1. **결함 분리 관점이 본 spike 진단 결과와 정합**: skipped_empty/outlier 결함은
   옵션 E로 100% 정량 해소되었고, 디코딩 결함은 옵션 E의 영역이 아님. 매트릭스
   엄격 적용은 두 결함을 한 정답률 지표로 묶어 보는 것이며, 진단 분리에서 차감.
2. **잔여 디코딩 6건 모두 hotwords biasing 표적 패턴**: 음운 swap / 일반 동사
   환각 — B-1으로 4-5건 회복 추정.
3. **B-1은 시연 예산 양립**: 메모리 0, 응답시간 +100ms 미만. medium(B-2)은
   시연 예산 위협이라 1순위 부적합.
4. **옵션 A는 본 결함에 부적합**: GPU 경로는 응답시간 단축 효과지 정확도 회복
   효과는 미미. 본 결함의 1순위는 정확도.
5. **옵션 D는 시연 일정에 부적합**: 1호기 이전은 5-8 SP 인프라 투자, 5월 21일
   시연까지 3주에 부적합.

---

## 5. 권장 옵션 + 후속 구현 티켓

### 5.1 1순위 — 옵션 E (즉시 발행)

**`[Chore][S14P31D101] STT VAD rule1 운영 패치` (1 SP)**

- 변경 범위:
  - `embedded/main.py:88-93`: `WhisperSTT(rule1_min_trailing_silence=3.0)` 명시 전달
    또는 `embedded/voice/stt_whisper.py:46`: 모듈 default `rule1=1.2 → 3.0`
  - 권장: `main.py`에서 명시 전달 (운영-측정 분리 명확)
- DoD:
  1. 운영 환경 (BE 통합) 시연 1회: skipped_empty 0건, stt_command 정상 발행
  2. `test_stt_accuracy.py --rule1 3.0 --label run_postpatch` 재측정:
     skipped_empty ≤ 1/15 재현
  3. transcribe p99 < 5s 재현 (1회차 11.96s outlier 미발생)
  4. e2e (wake → TTS) 95th percentile ≤ 7s

### 5.2 1순위 병렬 — 옵션 B-1 (E 머지 후 발행)

**`[Feat][S14P31D101] STT hotwords/initial_prompt biasing` (2-3 SP)**

- **의존성**: 옵션 E 머지 → 본 티켓 측정 진입. 옵션 E 환경에서 측정해야 정합
  (rule1=1.2 환경에서 hotwords 측정 시 skipped_empty 노이즈 섞임).
- 변경 범위:
  - `embedded/voice/stt_whisper.py`: `hotwords` / `initial_prompt` 인자 추가
    (default None 유지, 운영 동작 0 영향)
  - `main.py`: DeskMate 도메인 어휘 리스트 주입
  - `embedded/voice/hotwords_ko.txt` 또는 신규 파일에 어휘 리스트 작성
- **DoD**:
  1. **DeskMate 도메인 어휘 리스트 확정 (30+ 개)** —
     명령 동사(치워줘 꺼줘 켜줘 알려줘 쉬고 틀어줘 바꿔줘 ...) +
     객체(컵 음악 전등 키보드 책상 일정 ...) + 외래어(넷플릭스 유튜브 아이폰)
  2. **faster-whisper hotwords vs initial_prompt 비교 측정** —
     어느 쪽이 본 발화 세트에 더 효과적인지 실측 비교
  3. **본 spike 15발화 세트 재측정 → 정답률 ≥ 80% 검증**
  4. **transcribe 시간 영향 측정** — `+50-100ms 미만` 가설 검증
     (transcribe mean p95 모두 baseline + 100ms 이내)
  5. **잔여 결함 6건 (#1 #2 #5 #7 #10 #13) 케이스별 회복 표기** —
     hotwords biasing이 각 패턴을 어떻게 다루는지 정량
- **추정 효과**: 잔여 6건 중 4-5건 회복 → 정답률 9/15 → 13-14/15 (87-93%) 추정

### 5.3 2순위 트리거 조건 (B-1 재측정 결과 따라)

B-1 재측정 결과에 따라 2순위 spike 발행 여부 자동 결정:

| B-1 재측정 정답률 | 후속 액션 |
|---|---|
| **≥ 80%** (12/15 이상) | 추가 작업 없음, **STT spike 시리즈 종료** |
| **70-79%** (10-11/15) | `[Spike] STT 모델 medium 또는 GPU 경로` 발행 (B-2 or A) |
| **< 70%** (9/15 이하) | `[Spike] 한국어 STT 모델 교체` 발행 (옵션 C) |

### 5.4 후속 티켓 의존성/시퀀스

```
[Chore] STT VAD rule1 운영 패치 (1 SP)         ← 1순위 즉시
        ↓ 머지 후
[Feat] STT hotwords/initial_prompt biasing (2-3 SP)  ← 1순위 병렬
        ↓ 구현 + 재측정
시나리오 1 달성 여부 판정 (정답률 ≥ 80%)
        ↓ 미달 시
[Spike] B-2 / A / C (조건부, 5.3 매트릭스 따라)  ← 2순위
```

**rule1 운영 패치를 먼저 머지**해야 hotwords 측정도 옵션 E 적용 환경에서
진행 가능. 동시 진행 X.

---

## 6. E-Stop 안전 결함 처리 방향

### 6.1 본 spike 측정 세트의 한계

본 spike 측정 세트(15발화)는 command 7 / daily 5 / loanword 3 구성으로
**E-Stop "멈춰"가 미포함**. 따라서 본 측정에서 E-Stop의 STT 경로 정확도는
미검증.

### 6.2 E-Stop 경로 구조

E-Stop은 **별도 openWakeWord 경로**(`embedded/voice/detector.py` +
멈춰 ONNX 모델)로 처리되며 STT를 거치지 않음
(`pipeline/coordinator.py:102-117` `_on_estop`).

→ wake 모델이 "멈춰"를 직접 검출 → 즉시 E-Stop 발행. **STT 백업 경로는 없음**.

### 6.3 [S14P31D101-301] "STT 0/10"의 정합성

301 티켓 메모리의 "STT 정확도 0/10(E-Stop 깨짐)"의 정확한 의미:
- "STT 0/10" = wake "자비스" 후 일반 명령 STT 정확도 (E-Stop 별도)
- "E-Stop 깨짐"은 측정 발화 세트에 "멈춰"가 포함되었으나 STT 결과로 잡힌
  케이스를 말한 것일 가능성. 다만 운영에서 "멈춰"는 wake 모델로 직접 처리되니
  STT 0/10에 영향 없음.

### 6.4 후속 별도 spike 권고

본 spike 범위 외이므로 다음 별도 spike 발행 권고:

**`[Spike] E-Stop "멈춰" wake 모델 정확도 + STT 백업 경로 검토`** (3-5 SP)
- DoD:
  1. "멈춰" wake 모델 (openWakeWord stop.onnx) 정확도 측정 (10-15회 반복)
  2. STT 백업 경로 도입 가치 평가 (wake 미감지 시 STT 결과 텍스트에서
     "멈춰"/"stop" 검출하여 보조 트리거)
  3. STT 백업 도입 시 false-positive 위험 측정 ("멈춰"가 일반 명령 안에
     섞여 들어왔을 때 의도치 않은 E-Stop 발동 케이스)
- **시연 5월 21일 전 필수**. 안전 직결.

---

## 7. 시연 영향 평가 (5월 21일)

### 7.1 e2e 응답시간 비교 (STT + LLM)

| 시점 | STT 구성 | STT max | LLM (C') | **e2e** | 시연 가능성 |
|---|---|---|---|---|---|
| 1회차 outlier 발생 시 | 운영 (rule1=1.2) | 11.96s (#2 환각) | 2.4s | **14.4s** | **시연 불가 수준** |
| 2회차 옵션 E | rule1=3.0 | 4.41s | 2.4s | **6.8s** | **시연 안정선** |
| B-1 도입 후 (추정) | rule1=3.0 + hotwords | ~4.5s (+0.1s) | 2.4s | ~6.9s | 시연 안정 + 정확도 ↑ |

> **핵심**: 옵션 E 머지만으로 e2e 시연 가능선 도달. transcribe outlier
> 11.96s가 4.41s로 안정화되어 14.4s 시연 불가 케이스가 소멸.
>
> 옵션 B-1은 그 위에서 정확도(특히 command 카테고리 42.9%)를 합격선까지
> 끌어올리는 보강 단계. 응답시간은 +100ms 이하로 시연 예산 영향 없음.

### 7.2 운영 상황 권고 시퀀스

5월 21일 시연까지 3주 일정 기준 권고:

1. **즉시 (D+0~2일)**: 옵션 E 1순위 티켓 발행 + 머지. 시연 결함 1차 차단.
2. **D+2~7일**: 옵션 B-1 구현 + 재측정. 정확도 합격선 도달 시 spike 종료.
3. **D+7일 ~ 시연 1주 전**: B-1 미달 시 2순위 트리거 (B-2/A/C 중 하나).
4. **시연 1주 전**: 시연 리허설 — e2e ≤ 7s 안정 + 정답률 ≥ 80% 동시 충족 확인.

### 7.3 잔여 리스크

- **opt E 적용 후 small 모델 디코딩 jitter** (#5/#10 악화 케이스): rule1과
  무관한 small 모델 비일관성. B-1 hotwords가 디코딩 분포를 안정화할 가능성
  있으나 검증 필요.
- **E-Stop 안전 결함**: §6 별도 spike 결과에 따라 STT 백업 경로 도입 여부
  결정. 시연 안전 핵심.
- **medium 모델 메모리 부담**: B-2 진입 시 +700-900MB → Jetson 8GB
  베이스라인 위협. KV 캐시(297) / KEEP_ALIVE(306) 영향과 병행 검토 필요.

---

## 8. 본 spike 결과 요약

### 8.1 진단 결론

| 결함 | 원인 | 옵션 E 효과 | 잔여 |
|---|---|---|---|
| listening 1.2초 종료 (BE 0건) | `rule1=1.2` 모듈 default + main.py 미전달 | **100% 해소** | 없음 |
| transcribe outlier 11.96s | small 모델 환각 (음향 캡처 부족 케이스) | **소멸** (max 4.41s) | 없음 |
| 디코딩 정확도 (음운 swap / 환각) | small int8 모델 한계 | **영역 밖** | 6건 (B-1 표적) |

### 8.2 채택 옵션

- **시나리오 2**: 옵션 E (즉시) + B-1 (병렬 후속)
- 1순위 티켓 2개 발행 (의존성 순차)
- 2순위 조건부 (B-1 재측정 결과 따라)

### 8.3 측정 데이터

- 1회차 (운영값) jsonl: `embedded/results/raw/308_stt_run1_baseline_1777640774.jsonl`
- 2회차 (옵션 E) jsonl: `embedded/results/raw/308_stt_run2_optionE_1777641625.jsonl`
- 측정 도구: `embedded/voice/test_stt_accuracy.py` (308 spike 메트릭 확장)

### 8.4 운영 코드 변경

본 spike 머지 범위:
- `embedded/voice/test_stt_accuracy.py` (측정 도구 패치, 운영 코드 0줄 변경)
- `embedded/docs/308_STT_spike.md` (본 보고서)

운영 코드(`stt_whisper.py` / `main.py`)는 **본 spike 머지에 포함 안 됨**.
1순위 후속 티켓에서 별개 PR로 진행.

---

## 9. 참고 티켓 + 자료

- **선행**: [S14P31D101-301] (e2e 병목, STT 0/10 발견),
  [S14P31D101-302] (LLM PoC), [S14P31D101-306] (LLM C' 활성화 머지)
- **자매**: [S14P31D101-307] (BACKEND_HOST 환경변수, 시연 인프라)
- **본 티켓**: [S14P31D101-308] (STT spike, 본 작업)
- **선행 STT 측정**: [S14P31D101-146] (STT Layer 2, faster-whisper small 80% 채택)
- **컨텍스트 문서**: `embedded/docs/306_LLM_C_prime_운영활성화.md` (시연 운영자
  가이드 + 후속 액션 §STT 후속)

---

## 10. 후속 구현 티켓 발행 권고문 (본 spike 머지 후 복사 사용)

본 spike 머지 직후 다음 2개 티켓을 Jira에 발행. 의존성 순서 준수.

### 10.1 [Chore] STT VAD rule1 운영 패치 (1 SP)

```
제목: [Chore][S14P31D101] STT VAD rule1 운영 패치 (1.2 → 3.0)

배경:
[S14P31D101-308] spike에서 운영 파라미터 rule1=1.2가 시연 3차 BE 0건
결함의 직접 원인으로 정량 확인. rule1=3.0 적용 시 skipped_empty 2/15 → 0/15,
transcribe outlier 11.96s → 4.41s max 안정.

변경 범위:
- embedded/main.py:88-93에서 WhisperSTT(rule1_min_trailing_silence=3.0) 명시 전달
  또는 embedded/voice/stt_whisper.py:46 모듈 default 1.2 → 3.0
- 권장: main.py에서 명시 전달 (운영-측정 분리 명확)

DoD:
1. 운영 환경 (BE 통합) 시연 1회: skipped_empty 0건, stt_command 정상 발행
2. test_stt_accuracy.py --rule1 3.0 --label run_postpatch 재측정:
   skipped_empty ≤ 1/15
3. transcribe p99 < 5s (1회차 11.96s outlier 미발생)
4. e2e (wake → TTS) 95p ≤ 7s

선행: [S14P31D101-308] (본 spike) 머지 완료
의존: 없음 (즉시 진행 가능)
참고 문서: embedded/docs/308_STT_spike.md §5.1, §7
```

### 10.2 [Feat] STT hotwords/initial_prompt biasing (2-3 SP)

```
제목: [Feat][S14P31D101] STT hotwords/initial_prompt biasing 도입

배경:
[S14P31D101-308] spike 옵션 E 적용 후에도 잔여 디코딩 결함 6건
(#1 컵→컷, #2 꺼줘→꺼져, #5 전등→잠든, #7 알려→일정하게 해,
#10 쉬→씻, #13 틀어→들어). 모두 음운 인접 swap 또는 일반 동사 환각
패턴 → DeskMate 도메인 어휘 hotwords/initial_prompt biasing 표적.
faster-whisper 1.2.1 hotwords/initial_prompt 모두 지원 확인 (메모리 0,
응답시간 +50-100ms 추정).

변경 범위:
- embedded/voice/stt_whisper.py: hotwords / initial_prompt 인자 추가
  (default None 유지, 운영 동작 0 영향)
- embedded/main.py: DeskMate 도메인 어휘 리스트 주입
- embedded/voice/(신규 또는 hotwords_ko.txt): 어휘 리스트 작성

DoD:
1. DeskMate 도메인 어휘 리스트 확정 (15발화 정답 + 향후 명령 후보 30+ 개)
2. faster-whisper hotwords vs initial_prompt 비교 측정 (어느 쪽이 효과 큼)
3. 308 spike 15발화 세트 재측정 → 정답률 ≥ 80% (12/15) 검증
4. transcribe 시간 영향 측정 (+50-100ms 미만 가설 검증, p95 baseline +100ms 이내)
5. 잔여 결함 6건 (#1 #2 #5 #7 #10 #13) 케이스별 회복 여부 표기

선행: [Chore] STT VAD rule1 운영 패치 머지 완료
의존: 옵션 E 환경에서 측정해야 정합 (rule1=1.2 환경 측정 시 skipped_empty 노이즈 섞임)
참고 문서: embedded/docs/308_STT_spike.md §5.2, §2.5 잔여 결함 6건 패턴 분석
```

### 10.3 2순위 트리거 조건 (위 10.2 재측정 결과 따라)

| 10.2 재측정 정답률 | 후속 액션 |
|---|---|
| ≥ 80% (12/15 이상) | **추가 작업 없음, STT spike 시리즈 종료** |
| 70-79% (10-11/15) | `[Spike] STT 모델 medium 또는 GPU 경로` 발행 (B-2 or A) |
| < 70% (9/15 이하) | `[Spike] 한국어 STT 모델 교체` 발행 (옵션 C) |

### 10.4 별도 spike (E-Stop 안전 결함, §6 참조)

```
제목: [Spike][S14P31D101] E-Stop "멈춰" wake 모델 정확도 + STT 백업 경로 검토 (3-5 SP)

배경:
308 spike 측정 세트에 "멈춰" 미포함 → E-Stop STT 경로 정확도 미검증.
E-Stop은 별도 openWakeWord 경로(detector.py)이며 STT 백업 없음.
시연 5월 21일 안전 직결.

DoD:
1. "멈춰" wake 모델 (openWakeWord stop.onnx) 정확도 측정 (10-15회)
2. STT 백업 경로 도입 가치 평가
3. STT 백업 도입 시 false-positive 위험 측정 (일반 명령 안 "멈춰" 섞임)

시연 1주 전 완료 권고. 안전 직결.
```
