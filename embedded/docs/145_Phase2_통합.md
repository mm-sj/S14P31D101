# S14P31D101-145 · Layer 1 웨이크워드 Phase 2 통합 가이드

담당: 김현준 · 선행: S14P31D101-144 (openWakeWord 자비스 단일 모델)

---

## 0. 작업 목적

Phase 1(144)의 단일 웨이크워드(`자비스`)를 **5종 멀티 키워드 감지 시스템**으로 확장하고, openWakeWord의 알려진 실전 이슈(cross-activation, 스트림 시작 FP)를 해소한다.

### 144 → 145 변화

| 항목 | 144 | 145 Phase 2 |
|------|-----|-------------|
| 웨이크워드 | 자비스 단일 | **자비스 + 멈춰 + 취소 + 응 + 네** (5종) |
| 모듈 경로 | `tts/wake_word/` | `voice/` |
| 감지기 | WakeWordDetector | **MultiWakeWordDetector** (제네릭 dict 기반) |
| 라우팅 | 없음 | **KeywordRouter** (카테고리별 우선순위 디스패치) |
| 동시 트리거 처리 | 없음 | **cross-suppression window** + dispatch_batch |
| 스트림 시작 FP | 있음 (~3s) | **warmup_sec**으로 차단 |

---

## 1. 배포된 산출물

### 학습 모델 (갤럭시북 RTX 4050 → scp 배포)

| 파일 | 크기 | 키워드 | 카테고리 |
|------|------|--------|---------|
| `models/openwakeword/jarvis_ko.onnx` | 205,430 B | 자비스 | WAKE (144 유지) |
| `models/openwakeword/stop_ko.onnx` | 205,430 B | 멈춰 | E_STOP |
| `models/openwakeword/cancel_ko.onnx` | 205,430 B | 취소 | CANCEL |
| `models/openwakeword/yes_ko.onnx` | 205,430 B | 응 | APPROVE |
| `models/openwakeword/confirm_ko.onnx` | 205,430 B | 네 | APPROVE |
| `models/openwakeword/melspectrogram.onnx` | 1,087,958 B | — | 공용 전처리 |
| `models/openwakeword/embedding_model.onnx` | 1,326,578 B | — | 공용 전처리 |

4종 신규 모델은 144 `jarvis_ko` 와 동일 아키텍처 (dnn, layer_size=32, steps=50000).

### 코드

```
embedded/voice/
├── __init__.py
├── detector.py          # MultiWakeWordDetector (warmup, batch callback)
├── router.py            # KeywordRouter (카테고리 + cross-suppression)
├── test_router.py       # 단위 테스트 16개
├── test_wake_live.py    # 라이브 마이크 감지 테스트
└── models/openwakeword/ # 모델 7종
```

---

## 2. 아키텍처

### 감지 파이프라인

```
┌──────────────────────────────────────────────────────────────────┐
│ 마이크 (16kHz, 80ms 청크) → sounddevice 콜백                    │
│                            ↓                                      │
│                   비동기 오디오 큐 (maxlen=50)                    │
│                            ↓                                      │
│                   openwakeword.Model.predict                      │
│                   (5개 ONNX 병렬 추론)                            │
│                            ↓                                      │
│                   key별 score (dict)                              │
│                            ↓                                      │
│       check_triggers: threshold + cooldown 필터링                 │
│                            ↓                                      │
│                   [(keyword, score), ...] 리스트                  │
│                            ↓                                      │
│        batch_callback(events) → KeywordRouter.dispatch_batch     │
│                            ↓                                      │
│        priority 정렬 + cross-suppression                          │
│                            ↓                                      │
│        카테고리별 handler 실행                                    │
└──────────────────────────────────────────────────────────────────┘
```

### 카테고리 우선순위 (router.KeywordCategory)

| 카테고리 | priority | 키워드 | 의미 |
|---------|----------|--------|------|
| E_STOP | 0 (최우선) | stop | 안전 정지 (FN 금지) |
| CANCEL | 1 | cancel | 진행 취소 |
| APPROVE | 2 | yes, confirm | 승인 |
| WAKE | 3 | jarvis | 웨이크워드 (Layer 2 진입) |

Priority 숫자가 **작을수록 우선순위 높음**.

---

## 3. 기술 결정 상세

### 3.1 비동기 콜백 + 배치 디스패치

**문제**: 초기 구현은 `callback(keyword, score)`를 트리거마다 개별 호출 → 같은 청크의 여러 키워드 동시 트리거 시 priority 정렬 불가.

**해결**: `stream()`에 `batch_callback` 옵션 추가, `dispatch_batch`로 priority 정렬 보장.

```python
# detector.stream(..., batch_callback=batch_callback)
def batch_callback(events: list[tuple[str, float]]) -> None:
    router.dispatch_batch(events)
```

### 3.2 Cross-suppression window

**문제**: openWakeWord의 context window(76 frames ≈ 1.52s)가 슬라이딩하면서, 같은 발화가 여러 청크에 걸쳐 **다른 키워드 모델에도 활성화**됨. 예:

```
[25.47] stop   0.969  ← "멈춰" 한 번 발화
[25.79] stop   0.983
[25.95] yes    0.943  ← 같은 "멈춰" 오디오가 yes 모델에도 반응 (embedding 겹침)
```

dispatch_batch는 **같은 청크** 내 다중 트리거만 정렬함. 실제론 청크 간 간격(80~300ms)으로 흩어져서 오기 때문에 batch 크기가 1인 경우가 대부분.

**해결**: `KeywordRouter(suppression_window_sec=1.0)`.

```python
def _should_suppress(self, category) -> bool:
    # 마지막 디스패치 후 window 안에서
    # 더 낮은 우선순위(strictly greater priority number)면 억제
    return category.priority > self._last_dispatch_category.priority
```

**규칙**:
- 같은 카테고리: **통과** (E-Stop 스팸 허용, 같은 의도 재발화 OK)
- 더 높은 우선순위: **통과** (E-Stop은 suppression 뚫고 항상 작동)
- 더 낮은 우선순위: **억제**

### 3.3 스트림 시작 FP 차단 (warmup_sec)

**문제**: 스트림 시작 직후 ALSA 버퍼 초기화, 마이크 DC offset 등 transient noise가 openWakeWord의 embedding에서 "응" 같은 단모음과 비슷하게 해석됨 → **yes/confirm FP**.

**해결**: `stream(warmup_sec=2.5)`.
- 처음 2.5초는 `predict()`만 호출해서 context window 채우고, 트리거는 억제.
- 2.5s = openWakeWord 76 frame context(~1.52s) + 안전 마진.

### 3.4 E-Stop cooldown 철학

**프로덕션 권장**: `stop` cooldown=**0.0** (매 청크 재발동 허용) + actuator handler에서 idempotent 처리 ("이미 정지 중이면 no-op").

**테스트 편의**: `test_wake_live.py`에서만 0.3s로 설정 → 1초당 ~3회로 로그 가독성 확보.

---

## 4. Threshold / Cooldown 실측 튜닝 이력

### Threshold 결정

| 키워드 | 무음 FP 실측 | 발화 max 실측 | 최종 threshold | 근거 |
|--------|-------------|-------------|---------------|------|
| jarvis | 0.578 | 0.964 | **0.6** | 무음 차단, 발화 여유 |
| stop | (무음 0건) | 0.986 | **0.3** | E-Stop: FN 금지 우선 |
| cancel | (무음 소수) | 0.943 | **0.55** | 안전 마진 |
| yes | 0.702, 0.870 | 0.984 | **0.75** | 여전히 0.87 FP 가능 (1음절 한계) |
| confirm | 0.525, 0.727 | 0.970 | **0.75** | 동일 |

**관찰**: 1음절 `yes(응)` / `confirm(네)`는 threshold만으론 FP 완전 차단 불가. 보고서 권고대로 **Layer 2 ASR에서 승인 variants("응/네/어/그래/알았어") 흡수** 필요.

### Cooldown

| 키워드 | 값 | 이유 |
|--------|-----|------|
| jarvis | 1.5s | 웨이크워드, Layer 2 진입 중복 방지 |
| stop | 0.3s (테스트) / 0.0s (프로덕션) | 안전 critical, handler idempotent |
| cancel | 1.0s | 표준 |
| yes, confirm | 1.0s | 표준 |

---

## 5. 단위 테스트 (test_router.py 16/16 통과)

주요 검증 항목:

| 테스트 | 검증 내용 |
|-------|----------|
| `test_category_priority_ordering` | E_STOP < CANCEL < APPROVE < WAKE 순서 |
| `test_default_keyword_mapping` | stop/cancel/yes/confirm/jarvis 기본 매핑 |
| `test_dispatch_batch_respects_priority` | batch 디스패치 priority 정렬 |
| `test_dispatch_latency_under_100ms` | 라우팅 지연 100ms 이내 (실측 0.003ms) |
| `test_suppression_blocks_lower_priority_within_window` | E_STOP 후 APPROVE 억제 |
| `test_suppression_allows_higher_priority_breakthrough` | APPROVE 후 E_STOP 통과 (안전) |
| `test_suppression_same_category_allowed` | E_STOP 연속 허용 |
| `test_suppression_disabled_by_default` | `suppression_window_sec=0`이면 비활성 |

---

## 6. 실측 (Jetson + Jabra SPEAK 410)

### Phase 2 초기 (suppression 없음)

54s, 55개 트리거:
- 한 발화 당 여러 키워드 cross-activation 관찰
- 예: "멈춰" → stop+yes+jarvis 동시 발동

### Cross-suppression + warmup 2.5s 적용 후

54s, 20개 트리거:
- stop 클러스터 23~28s: 전부 stop만 (cross-activation 제거됨)
- cancel 클러스터 31~37s: 전부 cancel만
- 남은 이슈: **yes 시작점 FP 3.15s 0.870** (1음절 한계)

**결론**: cross-suppression으로 cross-activation은 거의 해소. 1음절 FP는 Layer 2로 이관 권장.

---

## 7. 프로덕션 통합 시 주의사항 (actuator 연동 단계)

### 7.1 E-Stop handler idempotent

```python
def estop_handler(keyword: str, score: float) -> None:
    if robot.is_estopped():
        return  # 이미 정지 상태, no-op
    robot.estop()
```

cooldown=0.0으로 매 청크 재발동 허용이 기본 철학. handler가 중복 실행 감내해야 함.

### 7.2 1음절 키워드 상태 기반 활성화 (선택)

```python
def approve_handler(keyword: str, score: float) -> None:
    if not dialog_state.is_waiting_confirmation():
        return  # 승인 대기 상태 아님 → FP 무시
    dialog_state.confirm()
```

idle 상태 FP는 handler가 걸러냄 → threshold 관대하게 유지 가능.

### 7.3 Windows/Jetson 경로 이원화 (기술부채)

- Windows(학습): `embedded/tts/models/openwakeword/`
- Jetson(런타임): `embedded/voice/models/openwakeword/`

같은 commit이지만 디렉토리 다름. 학습 측 commit이 pull돼도 Jetson `voice/`에 자동 반영 안 됨 — scp 병행 필요. 향후 merge/정리 작업 예정.

---

## 8. 후속 연결 작업

- [ ] Actuator handler 등록 (robot arm E-Stop, 대화 상태머신 승인)
- [ ] 1음절 승인 variants Layer 2 ASR 흡수 ("어/그래/예/네네/응응")
- [ ] Windows/Jetson `tts/` vs `voice/` 디렉토리 통합
- [ ] 프로덕션 config 분리 (`test_wake_live.py`의 테스트용 DEFAULT vs 프로덕션 권장값)
- [ ] 장시간 실전 사용 로그 수집 후 threshold 재튜닝

---

## 9. 변경 파일

**Phase 2 통합 시 추가/수정**:

| 파일 | 상태 | 주요 변경 |
|------|------|----------|
| `voice/router.py` | 신규 | KeywordRouter, cross-suppression |
| `voice/test_router.py` | 신규 | 단위 테스트 16개 |
| `voice/test_wake_live.py` | 신규 | 5종 라이브 감지 + batch_callback |
| `voice/detector.py` | 수정 | batch_callback, warmup_sec 파라미터 |
| `voice/models/openwakeword/` | 신규 모델 4종 | stop/cancel/yes/confirm |

**상속 (144 자산 유지)**:
- `voice/detector.py` MultiWakeWordDetector 베이스
- `voice/models/openwakeword/jarvis_ko.onnx`
- `voice/models/openwakeword/melspectrogram.onnx`
- `voice/models/openwakeword/embedding_model.onnx`
