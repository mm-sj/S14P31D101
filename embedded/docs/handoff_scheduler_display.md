# schedule_alert 화면 표시 인계 (S14P31D101-317)

**대상**: 통신/표시 담당
**현 상태**: 오디오 경로 완성, 화면 표시는 미구현 (자유 설계)

## 지금 동작하는 것

```
사용자: "10분 뒤에 알려줘"
  → LLM (qwen3:1.7b, prompt v4): schedule_alert, destination="600"
  → mode/router.py 분기 → scheduler.GLOBAL_SCHEDULER.schedule(600)
  → 즉시: speak("10분 뒤에 알려드릴게요!")  [캐시 hit]
  → 600초 후: speak("말해주신 시간이 됐어요!")  [캐시 hit]
```

오디오만으로 시연 가능. 화면은 부가 기능.

## 핵심 파일

| 파일 | 역할 |
|---|---|
| `embedded/scheduler.py` | `AlertScheduler` + `GLOBAL_SCHEDULER` (인프로세스 `threading.Timer`) |
| `embedded/llm/validation.py` | `schedule_alert` 액션 + destination 검증 (5초~12시간) |
| `embedded/llm/prompt_v4.py` | LLM 룰 #9 + 예시 3종 (10분/1시간/30초/절대시각 거절) |
| `embedded/mode/router.py` | `action=="schedule_alert"` 분기 |
| `embedded/llm/bench_interactive.py` | 동일 분기 (테스트용) |
| `embedded/tts/cache_demo/` | 시연용 멘트 mp3 (10분뒤/말해주신 시간이 됐어요 등) |

## scheduler 현재 API

```python
from scheduler import GLOBAL_SCHEDULER

aid = GLOBAL_SCHEDULER.schedule(delay_sec, alert_text="말해주신 시간이 됐어요!")
GLOBAL_SCHEDULER.cancel(aid) -> bool
GLOBAL_SCHEDULER.list_pending() -> list[ScheduledAlert]
```

`ScheduledAlert`: `id`, `fire_at` (unix epoch), `alert_text`, `timer`.

## 통신 채널 후보 (현재 사용 가능)

| 채널 | 모듈 | 메서드 |
|---|---|---|
| LCD | `lcd/serial_bridge.SerialBridge` | `send_display_update(mode, status, message)`, `send_voice_event(state, msg)` — 인스턴스는 `main.py` 에서 생성 |
| FE (간접) | `network/ws_publisher.WSPublisher` → 2호기 BE → FE WS | 기존 publish 패턴 따름. `publish_alert(payload)` 같은 메서드 신규 추가 권장 |

## 통합 가이드 (제안 — 자유 변경)

### 옵션 1: 직접 호출 (가장 간단, 30분)
`scheduler._fire()` 안에 직접 LCD/WS 호출.
- 장점: 빠름
- 단점: scheduler에 결합. 채널 추가 시 또 수정.

### 옵션 2: listener 패턴 (권장, 1시간)
scheduler에 `register_listener(callback)` 추가, main.py에서 LCD/WS handler 등록.

```python
# scheduler.py 확장 예시
from dataclasses import dataclass
from typing import Literal, Callable

@dataclass
class AlertEvent:
    kind: Literal["scheduled", "fired", "cancelled"]
    id: int
    alert_text: str
    fire_at_epoch: float
    requested_delay_sec: int
    requested_at_epoch: float

# AlertScheduler 에 추가:
def register_listener(self, cb: Callable[[AlertEvent], None]) -> None: ...
# schedule/cancel/_fire 각 지점에서 listener 순회 호출
```

```python
# main.py 등록부 (예시)
def lcd_listener(ev: AlertEvent):
    if ev.kind == "scheduled":
        lcd.send_display_update(mode_state.get(), "active",
                                f"⏰ {ev.requested_delay_sec//60}분 후")
    elif ev.kind == "fired":
        lcd.send_voice_event("alert", ev.alert_text)
    elif ev.kind == "cancelled":
        lcd.send_display_update(mode_state.get(), "active", "")  # 알람 표기 제거

def ws_listener(ev: AlertEvent):
    ws_pub.publish_alert(ev)  # WSPublisher 신규 메서드

GLOBAL_SCHEDULER.register_listener(lcd_listener)
GLOBAL_SCHEDULER.register_listener(ws_listener)
```

## 권장 표시 형식 (자유 변경)

| 시점 | LCD | FE |
|---|---|---|
| 등록 | "⏰ N분 후 알림" 1~2초 | 토스트 "N분 뒤 알림 등록됨" |
| 발화 | 큰 글자 "⏰ 시간됨!" | 상단 배너 (TTS는 audio path가 알아서 재생) |
| 취소 | 클리어 | 토스트 회색 |

## 시연 시나리오 (확인용)

- "30초 뒤에 알려줘" → 즉시 확인 + 30초 후 알람 (단축 테스트)
- "10분 뒤에 알려줘" → 일반 케이스
- "내일 7시에 깨워줘" → 거절 (지원 안 함)
- 알람 발화 직전에 다른 동작(모드 전환)과 겹쳐도 audio sink 충돌 없는지 확인

## 한계 (감안)

- **인프로세스 휘발**: 프로세스 재시작 시 예약 사라짐. 영속화 필요하면 SQLite/JSON 파일 확장 (별도 트랙).
- **알림 내용 일반화**: 현재 "말해주신 시간이 됐어요!" 고정. 사용자별 사연 ("회의 알림") 반영하려면 LLM 출력에 `alert_text` 필드 추가 + 동적 TTS 합성 필요 (인터넷 의존).
- **시각/위치는 동적**이라 캐시 miss → edge-tts 라이브 합성. 인터넷 없으면 Layer 3 침묵. 알림 발화는 캐시 hit이라 무관.

## 연관 문서

- `embedded/docs/llm_voice_latency_optimization.md` — latency 최적화 전반
- `embedded/tts/cache_manifest.py` — 시연 mp3 풀
