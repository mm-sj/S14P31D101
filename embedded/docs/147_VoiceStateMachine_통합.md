# 147 VoiceStateMachine 통합 — 음성 인프라 + 1호기↔2호기 자율 파이프라인

> 작성일: 2026-04-28
> 담당: 김현준 (KHJ)
> 티켓: S14P31D101-149 + 293 + 147 + 294 + 148 (+ 292 복구)
> 브랜치: `em` (모두 머지됨)

---

## 0. 작업 목적

146까지 마무리된 Layer 1(웨이크워드) + Layer 2(STT) 위에, 다음 두 가지를 얹어
**1호기 음성 파이프라인을 프로덕션 가동 상태**로 끌어올린다.

1. 음성 모듈 간 상태 공유 인프라 (`VoiceStateMachine` + `AudioBus` + `PerceptionBus`)
2. STT 결과를 1호기 → 2호기 → BE로 흘려보내는 `stt_command` JSON 발행 경로

완료 조건:
- 4상태 (`IDLE/WAKE/LISTENING/RESPONDING`) 전이가 정상 동작
- TTS 출력 중 자기 목소리를 다시 STT가 잡지 않음 (echo 차단)
- STT 텍스트가 WS 메시지로 2호기에 도달

## 1. 티켓 구성과 머지 순서

| 티켓 | 커밋 | 머지일 | 핵심 |
|---|---|---|---|
| **292** | c1d2583 | 04-27 | `ws_publisher.py` 복구 (revert 사고 대응) |
| **149** | bf654d2 | 04-27 | `state.py` + `audio_bus.py` + `perception_bus.py` 신규 |
| **293** | a9ffa03 | 04-27 | `VoicePipeline`에 `VoiceStateMachine` 주입 |
| **147** | 58bfab4 | 04-27 | `Coordinator`에서 `VoiceStateMachine` 인스턴스 + `_speak`에 RESPONDING 전이 |
| **294** | 8633b6a | 04-28 | RESPONDING 동안 STT feed 차단 (echo 방지) |
| **148** | 31481fb | 04-28 | `stt_command` WS 메시지 발행 (1호기 → 2호기) |

> 292는 `f2b9901` revert 사고 때 `ws_publisher.py`가 함께 사라진 것을 되살린 fix.
> 새 기능이 아니므로 본 문서에서는 \"전제\"로만 언급한다.

## 2. 4상태 모델

```
IDLE ──웨이크워드 감지──▶ WAKE ──첫 발화 청크 도달──▶ LISTENING
  ▲                                                       │
  │                                                       │ STT endpoint/timeout
  │                                                       ▼
  └───── TTS 끝 ───── RESPONDING ◀───── _speak() 진입 ─── on_text 콜백
```

| 상태 | 의미 | 진입 조건 | 이탈 조건 |
|---|---|---|---|
| `IDLE` | 대기. 웨이크워드만 감지 | 부팅 / TTS 종료 / STT 종료 | 웨이크워드 감지 |
| `WAKE` | 발화 시작 대기 | 웨이크워드 감지 | 첫 발화 청크가 STT에 들어감 |
| `LISTENING` | 발화 수집 중 | STT 활성 + 청크 feed 시작 | endpoint/timeout/stop |
| `RESPONDING` | TTS 출력 중 | `_speak()` 진입 | TTS 종료 (`finally`) |

설계는 `mode/state.py` 패턴(threading.Lock + 구독 + 락 밖 콜백)을 그대로 따라간다.
> 같은 패턴을 음성 쪽에 또 한 번 도입한 이유: 모드 토픽과 음성 토픽은 라이프사이클이
> 달라서(모드는 사용자 명령으로 천이, 음성은 마이크 이벤트로 천이) 같은 인스턴스에
> 합치기보다 *같은 패턴으로 분리*하는 편이 단순하다.

## 3. 산출물

### 신규 파일 (티켓 149)

```
embedded/
├── voice/
│   ├── state.py                # VoiceStateMachine + VoiceState enum
│   └── audio_bus.py            # 마이크 청크 fan-out 큐 (oldest-drop)
├── vision/
│   └── perception_bus.py       # YOLO 결과 단일 슬롯 + stale 만료
└── tests/
    ├── voice/
    │   ├── test_state.py             # 4 시나리오 (초기/전이/예외 격리/재진입)
    │   ├── test_state_integration.py # state ↔ perception_bus 모킹 통합
    │   └── test_audio_bus.py
    └── vision/
        └── test_perception_bus.py
```

### 수정 파일 (티켓 293/147/294/148)

| 파일 | 변경 |
|---|---|
| `voice/voice_pipeline.py` | `state_machine` Optional 인자 추가, 4상태 전이 + RESPONDING feed 차단 |
| `pipeline/coordinator.py` | `VoiceStateMachine` 인스턴스 + `_speak` RESPONDING/IDLE 전이 + STT 콜백에서 `send_stt_command` |
| `network/ws_publisher.py` | `send_stt_command(text)` 메서드 + `perception_bus` Optional 인자 |

### 단위 테스트

- `test_state`: 초기 IDLE / 4 전이 / 같은 상태 전이 무시 / 구독자 예외 격리 / 콜백 안 transition() 재진입
- `test_state_integration`: 콜백에서 `perception_bus.latest()` 호출 / perception 예외가 상태 전이를 막지 않음
- `test_audio_bus`: 다중 구독자 fan-out, 큐 풀 시 oldest drop
- `test_perception_bus`: latest / stale_after / age_seconds

총 17/17 PASS.

## 4. 인터페이스

### VoiceStateMachine

```python
from voice.state import VoiceState, VoiceStateMachine

sm = VoiceStateMachine()
sm.subscribe(lambda old, new: print(f"{old.value} -> {new.value}"))
sm.transition(VoiceState.WAKE)
assert sm.current == VoiceState.WAKE
```

동시성 보증:
- `transition()`은 `threading.Lock`으로 보호
- 구독자 콜백은 lock **밖**에서 호출 → 콜백 안에서 `transition()` 재호출 가능 (재진입 데드락 없음)
- 한 구독자의 예외는 다른 구독자에게 전파되지 않음 (try/except + `logger.exception`)
- 같은 상태로의 전이는 무시 (no-op)

### AudioBus

```python
from voice.audio_bus import AudioBus

bus = AudioBus(queue_size=100)
sherpa_q = bus.subscribe()
vad_q = bus.subscribe()

def on_audio(indata, frames, time_info, status):  # sounddevice 콜백
    bus.publish(bytes(indata))
```

큐가 가득 차면 가장 오래된 청크를 버리고 새 청크를 넣는다 (실시간성 우선).
sounddevice 콜백은 논블로킹이어야 하므로 `put_nowait`만 사용.

### PerceptionBus

```python
from vision.perception_bus import PerceptionBus

bus = PerceptionBus()
bus.publish({"objects": [{"label": "cup"}]})
perception = bus.latest(stale_after=2.0)  # 2초 지났으면 None
```

큐가 아닌 **단일 슬롯**(가장 최근 값만 유지). YOLO 결과는 누적 의미가 없고
오래된 perception은 신뢰할 수 없으므로 `stale_after`로 만료 처리.

### Coordinator 통합 (티켓 147)

```python
class Coordinator:
    def __init__(self, ...):
        self._voice_state = VoiceStateMachine()

    def _speak(self, text):
        self._voice_state.transition(VoiceState.RESPONDING)
        try:
            ... # edge-tts 합성 + 재생
        finally:
            self._voice_state.transition(VoiceState.IDLE)

    def run(self):
        self._pipeline = VoicePipeline(
            detector=..., stt=..., on_text=self._on_text,
            state_machine=self._voice_state,  # ← 주입
        )
```

### VoicePipeline 통합 (티켓 293/294)

핵심 변경 위치:

```python
# _handle_wake() — 웨이크 직후 IDLE → WAKE
self._state_machine.transition(VoiceState.WAKE)

# run() 루프 — 첫 feed 직전 WAKE → LISTENING
if self._stt.is_active and not wake_this_chunk:
    if self._state_machine.current == VoiceState.RESPONDING:
        continue  # ← 294: TTS 중이면 echo 방지
    if self._state_machine.current == VoiceState.WAKE:
        self._state_machine.transition(VoiceState.LISTENING)
    self._stt.feed(chunk_f32)

# _wrap_on_text() — STT 종료 시 → IDLE
finally:
    self._state_machine.transition(VoiceState.IDLE)
```

`state_machine`은 Optional이라 기존 호출자(테스트, 단독 실행) 영향 없음.

## 5. RESPONDING 동안 STT feed 차단 (티켓 294)

### 문제

146 단계에서 발견된 echo 사고: TTS가 Jabra 스피커로 출력하는 동안 같은 Jabra
마이크 입력으로 다시 들어와 Whisper가 자기 목소리를 명령으로 인식 → 무한 루프.

### 해결

`VoicePipeline.run()`에서 `stt.feed()` 직전에 한 줄 가드:

```python
if self._state_machine.current == VoiceState.RESPONDING:
    continue
```

`_speak()`가 `try/finally`로 RESPONDING 전이를 보장하므로, TTS 도중 들어온
모든 청크는 STT로 흐르지 않는다. `_handle_wake()` 자체는 detector 결과만 보고
별도 분기를 가지지 않으므로 영향 없음 (애초에 RESPONDING 중에는 detector도
warmup 후 청크를 받지만 wake 감지가 거의 안 되는 분포).

### 한계

- TTS 종료 직후 0~1청크(80ms) 동안 잔향이 마이크에 남을 수 있음. 운영상은
  `RESPONDING → IDLE` 직후 다음 wake 감지까지 충분한 사용자 갭이 있어 문제 없음.
- 더 강한 차단이 필요하면 IDLE 복귀에 `cooldown_after_tts` 100~200ms를 두는
  방안이 있으나 현 단계에선 과도하게 판단해 적용 안 함.

## 6. stt_command WS 발행 (티켓 148)

### 메시지 스키마

`docs/07_통신_프로토콜_전체.md` §4 status 스키마와 같은 형식:

```json
{
  "type": "stt_command",
  "timestamp": "2026-04-28T01:07:31.123Z",
  "text": "컵 좀 치워줘",
  "objects": []
}
```

`objects`는 `PerceptionBus.latest(stale_after=2.0)`에서 받은 YOLO 결과를 넘긴다.
perception_bus 미주입(`None`) 또는 stale 시 빈 리스트.

### 흐름

```
사용자 발화
  ↓
Whisper STT
  ↓
Coordinator._on_text(text)
  ├─→ ws_publisher.send_stt_command(text)  ← NEW
  │       ↓ 큐 → asyncio 워커
  │   2호기 ws://192.168.10.2:9000/ws
  │       ↓
  │   BE jetson_bridge
  │
  └─→ ModeRouter.route(text) → _speak(tts_text)
```

`send_stt_command`는 best-effort: 큐가 가득 차면 warn만 띄우고 메인 파이프라인은
계속 진행 (mode_state 변경 발행과 동일한 fail-soft 정책).

### 미통합 (의도적)

YOLO publisher 쪽 `perception_bus.publish()`는 D456/YOLO 통합 시점(별 티켓)에
배선한다. 그 전까지 `objects`는 항상 `[]`로 나간다. BE 측은 빈 리스트도
정상 케이스로 처리하기로 합의됨.

## 7. 한눈에 보는 의존 그래프

```
                  ┌──────────────────┐
                  │  Coordinator      │
                  │  ───────────────  │
                  │  _voice_state ────┼──▶  VoiceStateMachine (149)
                  │  _speak ──────────┼──▶  RESPONDING/IDLE 전이 (147)
                  │  _on_text ────────┼──▶  send_stt_command (148)
                  └─────┬─────────────┘
                        │
                        │ injects
                        ▼
                  ┌──────────────────┐
                  │  VoicePipeline    │
                  │  state_machine ───┼──▶  WAKE/LISTENING/IDLE 전이 (293)
                  │  feed gate ───────┼──▶  RESPONDING 차단 (294)
                  └──────────────────┘

     ┌──────────────────┐         ┌──────────────────┐
     │  WSPublisher     │         │  PerceptionBus    │
     │  (292 복구 +     │◀────────┤  (149)            │
     │   148 stt_cmd)   │ latest  │                   │
     └──────────────────┘         └──────────────────┘
                                          ▲
                                          │ publish
                                          │
                                  (YOLO 통합은 별 티켓)
```

`AudioBus`는 149로 추가만 해두고 현 시점에는 `VoicePipeline`이 자체 deque로
fan-out 중이라 아직 미사용. 차후 다중 STT/VAD 컨슈머 분리 시 도입 예정.

## 8. 테스트 / 회귀

### 단위

```bash
cd embedded
.venv/bin/python -m unittest tests.voice.test_state tests.voice.test_state_integration \
                              tests.voice.test_audio_bus tests.vision.test_perception_bus -v
# 17 tests
```

### 통합 (수동, 1호기 + 2호기 + Jabra)

1. 1호기 `python -m pipeline.coordinator` 기동
2. 2호기 `python -m network.server` 기동
3. \"자비스\" → 발화 → 로그에서 다음 순서 확인
   ```
   voice state: idle -> wake
   voice state: wake -> listening
   ws_publisher sent: {"type": "stt_command", ...}
   voice state: listening -> idle
   voice state: idle -> responding
   voice state: responding -> idle
   ```
4. TTS 출력 중 마이크에 사람 목소리를 추가로 넣어도 STT가 다시 트리거되지
   않는지 확인 (RESPONDING 차단 동작).

## 9. 후속 / 미통합 항목

- **AudioBus 실배선**: 현재 `VoicePipeline`이 자체 deque로 fan-out 중. 나중에
  detector/STT 외 VAD 노드가 들어오면 `AudioBus`로 교체.
- **PerceptionBus publisher**: YOLO 통합 티켓에서 `bus.publish()` 추가. 그
  시점에 `Coordinator`가 `WSPublisher(perception_bus=bus)`로 전달.
- **2호기 stt_command 핸들러**: 발행 측만 끝났음. 2호기 server 측 type 분기는
  BE 합의 후 별 티켓.
- **Echo 잔향 cooldown**: 운영 회귀로 잡히면 IDLE 복귀에 100~200ms cooldown 추가.

## 10. 변경 파일 요약

| 파일 | 상태 | 티켓 |
|---|---|---|
| `voice/state.py` | 신규 | 149 |
| `voice/audio_bus.py` | 신규 | 149 |
| `vision/perception_bus.py` | 신규 | 149 |
| `tests/voice/test_state.py` | 신규 | 149 |
| `tests/voice/test_state_integration.py` | 신규 | 149 |
| `tests/voice/test_audio_bus.py` | 신규 | 149 |
| `tests/vision/test_perception_bus.py` | 신규 | 149 |
| `voice/voice_pipeline.py` | 수정 | 293 + 294 |
| `pipeline/coordinator.py` | 수정 | 147 + 148 |
| `network/ws_publisher.py` | 복구(292) + 수정(148) | 292 + 148 |
