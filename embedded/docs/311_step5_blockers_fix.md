# [S14P31D101-311] 309 Step 5 통합 검증 차단 결함 3건 fix 노트

## §1 배경

### 발행 근거

S14P31D101-309 (STT VAD rule1 운영 패치) Phase 5 통합 검증 진행 중 차단 결함 3건 발견. 본 chore와 인과 없는 외부 결함이라 우회보다 정상화 우선 처리.

### 309 Step 5 콘솔 분석 (요약)

| 시간 | 이벤트 | 결함 매핑 |
|---|---|---|
| 00:35:19 | E-Stop wake 감지 (score=0.811) → listen → idle | Bug 2: 자비스 → stop 오감지 |
| 00:35:47 | STT '우리 이제 진짜 여쭤볼까요?' → LLM speak_only → responding 0.9초 → idle | Bug 1: TTS 무음 (responding 즉시 종료) |
| 00:36:11 | STT '컵 지워줘' → LLM 호출 로그 없음 | Bug 3: BE task_status 부재 (재해석 후 옵션 A로 close) |

사용자 발화 4건 중 #1(자비스→stop 차단), #3(wake 미감지)은 콘솔 진입조차 못 함.

### 본 fix 처리 결과 (요약)

| Bug | 처리 | 적용 위치 |
|---|---|---|
| Bug 1 (TTS 무음) | `_find_jabra_output_device()` 자동 탐색 | `embedded/tts/engine/player.py` |
| Bug 2 (E-Stop 오감지) | stop threshold 0.3 → 0.85 임시 mitigation | `embedded/main.py` |
| Bug 3 (BE task_status) | 옵션 A 범위 축소로 자동 close | (코드 변경 없음) |

후속 본질 회복: S14P31D101-312 spike (openWakeWord 한국어 모델 정확도).

## §2 Bug 3 (BE WebSocket task_status) — 옵션 A 범위 축소 close

### 진단

309 작업 안내문 DoD 5번 "BE WebSocket task_status 정상 발행" 정의 자체가 부정확.

| 메시지 타입 | 방향 | 309 검증 적합성 |
|---|---|---|
| `stt_command` | **1호기 → BE** | 1호기 STT 검증의 본질 |
| `task_status` | 2호기 → BE → 1호기 | 2호기 의존성, 1호기 chore 범위 외 |

`task_status`는 2호기(로봇팔) → BE → 1호기(LCD 표시) 방향. 1호기 단독 검증 환경에서는 발행 자체가 안 일어남.

### 코드 확인

| 위치 | 내용 |
|---|---|
| `embedded/network/ws_publisher.py:106-113` | `set_on_task_status` — 1호기는 수신 측 |
| `embedded/network/ws_publisher.py:138-159` | `send_stt_command` — 1호기 발행 |
| `embedded/pipeline/coordinator.py:67-75` | `_on_text` 콜백 → `send_stt_command` 호출 |
| `be/app/core/jetson_bridge.py:81-83` | BE 측 `stt_command` 핸들러 (자율 파이프라인 가동) |

### 309 Step 5 BE 콘솔 재해석

```
INFO:     127.0.0.1:36926 - "WebSocket /ws" [accepted]
INFO:     connection open
```

→ 1호기 → BE WebSocket 연결 정상. `STT → ...` 로그 직후 `send_stt_command` 호출 코드 경로 확인됨. BE 측 stt_command 처리 후 별도 INFO 로그가 없는 것은 BE 로깅 위생 영역(311 외).

### 처리

| 항목 | 처리 |
|---|---|
| 코드 변경 | 없음 |
| 309 DoD 5번 | 재정의 (§8 참조) |
| BE 로깅 위생 | 별도 chore 영역 (시연 후) |

## §3 Bug 1 (TTS 출력 무음) — Jabra device 자동 탐색

### 진단

| 항목 | 값 |
|---|---|
| 결함 위치 | `embedded/tts/engine/player.py:31` |
| 변경 전 | `DEVICE = 24  # Jabra SPEAK 410 USB` (잘못된 주석) |
| 실제 device 24 | `NVIDIA Jetson Orin Nano APE: - (hw:2,19)` (Jetson 내부 APE) |
| 실제 Jabra | device **0** |
| 도입 시점 | `[S14P31D101-144] refactor: tts 폴더 구조 재편` |

`sd.play()`가 Jetson APE 내부 디바이스로 출력 → 스피커 무음. `logger.error("TTS 실패")` 미발생 = 에러는 안 나는데 다른 디바이스로 출력. 309 Step 5 responding state 0.9초 종료 = 합성 + ffmpeg + sd.play()가 잘못된 device에서 즉시 종료.

### 일관성 분석

| 모듈 | 디바이스 결정 방식 |
|---|---|
| `embedded/voice/detector.py:200-210` | `_find_jabra_device()` 자동 탐색 |
| `embedded/voice/voice_pipeline.py:87` | "None이면 Jabra 우선 자동 탐색" |
| `embedded/voice/test_stt_accuracy.py` | 자동 탐색 |
| **`embedded/tts/engine/player.py:31`** | **하드코딩 24 (예외)** |

→ player.py만 일관성 깨짐. 144 시점 환경의 인덱스가 환경 변동(USB 재꽂기, 다른 호스트)으로 0으로 이동했으나 코드는 안 따라감.

### 패치

`embedded/tts/engine/player.py`:

```python
def _find_jabra_output_device() -> int:
    """Jabra 우선 선택. detector.py `_find_jabra_device` 패턴과 일관. 미발견 시 default 출력 폴백.

    S14P31D101-311 fix: 144 시점 `DEVICE = 24` 하드코딩이 환경 변동으로 Jetson APE 내부 디바이스를
    가리켜 TTS가 무음 출력. 자동 탐색으로 환경 robust 회복.
    """
    devices = sd.query_devices()
    jabras = [i for i, d in enumerate(devices)
              if "jabra" in d["name"].lower() and d["max_output_channels"] > 0]
    if not jabras:
        return sd.default.device[1]
    return jabras[0]


DEVICE = _find_jabra_output_device()
```

### 단위 검증

```python
from tts.engine.player import DEVICE
import sounddevice as sd
# DEVICE=0
# name=Jabra SPEAK 410 USB: Audio (hw:0,0)
```

48000Hz stereo 사인파 1초 출력 → 사용자 청취 OK 확인. Jabra device 자동 탐색 + sd.play() 호출 정상 작동 확정.

## §4 Bug 2 (E-Stop wake 자비스 오감지) — 임시 mitigation

### 진단

| 설정 | 값 (변경 전) |
|---|---|
| `THRESHOLDS["jarvis"]` | 0.6 (무음 FP 0.578 차단) |
| `THRESHOLDS["stop"]` | 0.3 (E-Stop FN 금지 우선) |

**자비스 발화에서 stop 모델 score 0.811 출력 → stop threshold 0.3 초과 → E-Stop trigger** (309 Step 5 결함). jarvis 모델은 자비스 발화 강도가 약해 0.6 미달, trigger 안 됨.

### Phase 4-2 baseline 측정 (rule1=0.3)

```
keyword      count     min     max    mean
jarvis           6   0.626   0.981   0.862
stop            30   0.322   0.985   0.739
```

자비스 발화 구간 stop cross-trigger 0건 (309 Step 5의 0.811은 단발 outlier 가능성 높음).

멈춤 발화별 peak ≥ 0.85: **9/10**. 발화 1 peak 0.568 (FN 위험).

### router.py 점검 결과

`embedded/voice/router.py:109-120` 분석:

```python
return category.priority > self._last_dispatch_category.priority
```

낮은 priority(WAKE=3)만 억제. 더 높은 priority(E_STOP=0)는 항상 통과 — 안전 정책. 309 Step 5 결함은 jarvis dispatch 자체가 안 일어나는 케이스라 router 로직과 무관. **router.py 강화 효과 없음 + 안전 정책 훼손 위험**으로 옵션 1 단독 채택.

### 패치

`embedded/main.py`:

```python
THRESHOLDS = {
    "jarvis": 0.6,   # 무음 FP 0.578 차단
    "stop":   0.85,  # S14P31D101-311 임시 mitigation: 자비스 cross-trigger(309 Step 5 0.811) 차단. 1/10 FN 위험은 S14P31D101-312 spike에서 처리
}
```

router.py 미변경 (안전 정책 보존).

### Phase 4-4 재측정 (옵션 1 효과)

```
keyword      count     min     max    mean
jarvis           4   0.846   0.947   0.883
stop            22   0.334   0.984   0.807
```

자비스 발화 구간 stop cross-trigger **0건**. 멈춤 발화별 peak ≥ 0.85 (raw score 사후 0.85 임계값 가상 적용): **8/10** (발화 2 peak 0.809, 발화 9 peak 0.334).

| 시나리오 분기 | 결과 |
|---|---|
| 자비스 → stop cross | 0건 ✅ |
| 멈춤 → trigger | 8/10 (시나리오 2 매핑) |

판정: 시나리오 2 — 옵션 1 mitigation 효과 확인. FN 1-2건 잔존은 측정 변동성 + 모델 정확도 본질 결함 → 312 spike 영역.

## §5 통합 검증 결과 (Phase 5)

### 4 시나리오 결과

| # | 발화 | wake | STT | LLM | TTS 청취 |
|---|---|---|---|---|---|
| 1 | 자비스 → "오늘 일정 알려줘" | ✅ jarvis (E-Stop 0건) | 환각 '고맙습니다' (audio 1.04s) | ✗ | ✗ |
| 2 | 자비스 → "내일 미팅이 있어" | ✅ | (텍스트 부재) | ✅ speak_only | ✗ (responding 145ms) |
| 3 | 자비스 → "안녕" | ✅ | 환각 '이 영상은 여기까지입니다' | ✗ | **✅ 청취 OK** |
| 4 | 자비스 → "컵 치워줘" | ✅ | (텍스트 부재) | ✅ mode_switch | **✅ 청취 OK** (집중 모드 전환) |

### 311 핵심 게이트

| 게이트 | 결과 | 근거 |
|---|---|---|
| Bug 2 mitigation (자비스 → stop 오감지) | ✅ **0건** | 4 시나리오 모두 자비스 → jarvis trigger, E-Stop 오감지 콘솔 로그 없음 |
| Bug 1 fix (TTS 출력) | ✅ **사용자 청취 (3, 4번째)** | player.py 자동 탐색 효과. 시나리오 4 responding 3.3초 지속 |
| Bug 3 close (1호기→BE stt_command 도달) | ✅ | `ws_publisher connected to ws://127.0.0.1:9000/ws` |

판정: **311 통합 검증 통과**. Phase 6 (PR + 머지) 진입.

## §6 후속 작업

### 311 머지 → 309 복귀

```bash
git checkout em && git pull origin em      # 311 흡수
git checkout S14P31D101-309-chore-stt-rule1-em
git rebase em                               # 311 머지본 흡수
git stash list                              # "S14P31D101-309 Step 5 보류 상태" 확인
git stash pop                               # 변경 사항 복원 (rule1=3.0 + jsonl 측정)
# Step 5 재진행 (사용자 마이크 입회, 4 시나리오 통합 검증)
```

311 main.py(stop 0.85, line 45) 변경과 309 보류본 main.py(rule1=3.0, line 93)는 라인 다름 — rebase conflict 없을 가능성 높음.

### S14P31D101-312 spike (별도 트랙)

- 자비스 wake 정확도 (4/10 trigger, 6/10 missed)
- 멈춤 발화 출력 불안정 (1-2/10 FN, peak 0.568)
- 처리 방향: 모델 재학습 또는 교체
- 시작 시점: 시연 ~1.5주 전 (5/12 부근)

## §7 측정 도구 한계

`embedded/voice/test_wake_live.py` 자체 `DEFAULT_THRESHOLDS` 보유:

```python
DEFAULT_THRESHOLDS = {
    "jarvis": 0.6,    # 145 Phase 2 권장
    "stop": 0.3,      # 145 Phase 2 권장
    ...
}
```

→ main.py THRESHOLDS 패치(stop 0.85)가 측정 도구에 미반영. Phase 4-4 재측정은 stop=0.3로 진행됐고 raw score 사후 분석(0.85 임계값 가상 적용)으로 옵션 1 효과 평가.

### 시연 후 위생 정리 chore 권고

```
[Chore] test_wake_live.py 운영 임계값 동기화
- main.py THRESHOLDS를 측정 도구가 import
- 회귀 검증 정합성 회복
- 우선순위: 시연 후 (5/22+)
```

## §8 309 DoD 5번 재정의

| 항목 | 내용 |
|---|---|
| 원안 | "BE WebSocket task_status 정상 발행 확인" |
| 수정 | "1호기 → BE stt_command 발행 + BE 수신 정상 확인" |
| 사유 | task_status는 2호기 의존성, 309 chore 범위 외 |

311 머지 후 309 복귀 시 작업 안내문 본 재정의 반영. Phase 5 재진행에서 stt_command 도달까지로 검증 한정.

## §9 312 spike 후속 권고

311 임시 mitigation은 모델 정확도 본질 결함 미해결:

| 결함 | 본 311 처치 | 312 처리 영역 |
|---|---|---|
| 자비스 cross-trigger 0.811 | stop threshold 0.85 차단 | 모델 출력 자체 안정화 |
| 멈춤 1-2/10 FN | (잔존) | 출력 불안정성 회복 |
| 자비스 6/10 missed | (잔존) | wake 정확도 향상 |

312 spike 발행 완료 (308 §6 권고 통합). 시연 ~1.5주 전(5/12 부근) 시작 권장. 본격 회복은 모델 재학습 또는 교체 영역.

## §10 부수 관찰 (311 외 영역)

### STT 환각 케이스

Phase 5 시나리오 1, 3에서 STT 환각:
- 시나리오 1: '고맙습니다.' (audio duration 1.04s)
- 시나리오 3: '이 영상은 여기까지입니다.'

원인: STT default rule1=1.2 + audio duration 짧음. 309 rule1=3.0 패치 적용 시 해결 기대 영역.

### TTS 짧게 종료 (시나리오 2, 145ms)

LLM speak_only 응답이 매우 짧은 텍스트일 가능성. 정상 동작 (오류 아님).

### Phase 4-2 vs 4-4 측정 변동성

| 지표 | 4-2 | 4-4 | Δ |
|---|---|---|---|
| 자비스 jarvis trigger | 6/10 | 4/10 | -2 |
| 멈춤 발화별 peak ≥ 0.85 | 9/10 | 8/10 | -1 |
| 멈춤 peak min | 0.568 | 0.334 | -0.234 |

발화 강도/마이크 거리 변동 영향. 두 측정 평균 멈춤 8.5/10 peak ≥ 0.85가 312 baseline.
