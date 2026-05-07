# 199. 졸음 감지 → tap_desk E2E

담당: **신재혁** (비전 + 규칙 트리거)

## 1. 개요

사용자 졸음을 감지하여 로봇이 책상을 두드려(tap_desk) 깨우는 기능.
LLM을 경유하지 않고 규칙 기반으로 즉시 트리거한다.

**제약**: focus 모드에서만 동작.

## 2. 감지 원리

### EAR (Eye Aspect Ratio)

MediaPipe FaceLandmarker 468개 landmark 중 눈 6점으로 EAR 계산.

```
EAR = (||p2-p6|| + ||p3-p5||) / (2 * ||p1-p4||)
```

| 인덱스 | 왼눈 | 오른눈 |
|--------|------|--------|
| p1~p6 | 33, 160, 158, 133, 153, 144 | 362, 385, 387, 263, 373, 380 |

- EAR < 0.2 → `is_eyes_closed = True`
- 양쪽 눈 EAR 평균 사용

### 졸음 판정 규칙

```
눈 감김 지속 0~10초   →  (대기)
눈 감김 지속 10초     →  경고 (level=1): TTS "졸리시면 스트레칭 해보세요!"
눈 감김 지속 10+10초  →  트리거 (level=2): TTS + BE에 tap 액션 POST
눈 뜸                →  즉시 리셋 (누적 0초로 초기화)
```

- 프레임 간 gap이 5초(`MAX_GAP_SEC`) 이상이면 누적 끊김 (카메라 프레임 드랍 대응)
- level=2 발동 후 자동 리셋 → 다시 20초 감김 시 재발동

## 3. 통신 파이프라인

```
┌─────────────── 1호기 (Perceive) ───────────────┐
│                                                 │
│  D405 카메라                                    │
│    ↓                                           │
│  PostureEngine.process()                        │
│    ├─ FaceAnalyzer.analyze() → FaceMetrics      │
│    │   └─ ear, is_eyes_closed                   │
│    └─ PostureResult                             │
│         ↓                                       │
│  vision_to_server.py _loop()                    │
│    │                                            │
│    ├─ TriggerPolicy.update(                     │
│    │    main_status, now,                       │
│    │    is_eyes_closed=face_metrics.is_eyes_closed│
│    │  )                                         │
│    │   ├─ level=1 → _handle_alert (TTS만)       │
│    │   └─ level=2 → _handle_drowsy_tap          │
│    │        ├─ MODE_STATE.get() != "focus" → 스킵│
│    │        ├─ TTS 재생 (1호기 스피커)           │
│    │        └─ POST /api/robot/command           │
│    │             action: "tap"                   │
│    │             target: "none"                  │
│    │             arm: "right"                    │
│    │             params.description: TTS 텍스트  │
│    │                                            │
│    └─ WS perception 전송 (posture.drowsy 포함)   │
│         └─ {is_eyes_closed, ear}                │
│                                                 │
└─────────────────────────────────────────────────┘
          │ POST                    │ WS
          ▼                        ▼
┌──────── BE (FastAPI) ────────────────────────────┐
│  /api/robot/command                              │
│    ├─ DB 이력 저장 (History)                      │
│    ├─ FE broadcast (action_pending, ttsText)     │
│    └─ jetson_bridge.send_message → 2호기 WS      │
└──────────────────────────────────────────────────┘
          │ WS command
          ▼
┌──────── 2호기 (Reason + Act) ────────────────────┐
│  server.py websocket_endpoint                    │
│    ├─ command 수신                               │
│    ├─ broadcast (대시보드 갱신)                    │
│    └─ _execute_policy(task_id, "tap", "none", "right")│
│         ├─ task_status: "executing" broadcast     │
│         ├─ policy_runner.run_policy()             │
│         │   └─ resolve_policy("tap", None)        │
│         │       → ("tap_desk", "right")           │
│         │   └─ 32_run_policy.sh (LeRobot ACT)     │
│         └─ task_status: "complete"/"failed"       │
└──────────────────────────────────────────────────┘
```

## 4. 관련 파일

| 파일 | 역할 |
|------|------|
| `vision/vision_pose.py` | FaceAnalyzer — EAR 계산, is_eyes_closed 판정 |
| `vision/posture/engine.py` | PostureEngine — 프레임당 face_metrics 생성 |
| `vision/posture/trigger_policy.py` | TriggerPolicy — 졸음 10+10초 상태 머신 |
| `scripts/vision_to_server.py` | _handle_drowsy_tap — LLM 우회 tap POST |
| `mode/state.py` | MODE_STATE — focus 모드 체크 |
| `gpu/policy_runner.py` | run_policy — action→LeRobot policy 매핑/실행 |
| `network/server.py` | command 핸들러 → _execute_policy |
| `llm/tools_schema.py` | tap 함수 스키마 (LLM 경로용, 규칙 트리거와 별도) |
| `tests/vision/test_drowsy_trigger.py` | 졸음 상태 머신 단위/E2E 테스트 |

## 5. 설정값

| 상수 | 값 | 위치 | 설명 |
|------|-----|------|------|
| `ear_threshold` | 0.2 | vision_pose.py | EAR 눈 감김 임계값 |
| `DROWSY_WARN_SEC` | 10.0 | trigger_policy.py | 경고까지 눈 감김 시간 |
| `DROWSY_FIRE_SEC` | 10.0 | trigger_policy.py | 경고 후 tap까지 추가 시간 |
| `MAX_GAP_SEC` | 5.0 | trigger_policy.py | 프레임 간 최대 허용 갭 |

## 6. LLM 경로와의 차이

| | 규칙 트리거 (현재 구현) | LLM 트리거 |
|---|---|---|
| 경로 | vision → TriggerPolicy → BE POST | vision → context → LLM → BE |
| 지연 | ~수백ms | ~20초 (Ollama 추론) |
| 조건 | is_eyes_closed 10+10초 | drowsy.is_drowsy=true + LLM 판단 |
| 모드 | focus만 | LLM이 자율 판단 |

규칙 트리거가 **응답 시간 2초 이내** 목표를 달성하기 위해 LLM을 우회한다.

## 7. 테스트

```bash
cd embedded
uv run python -m pytest tests/vision/test_drowsy_trigger.py -v
```

### 테스트 항목

| 테스트 | 검증 내용 |
|--------|----------|
| test_no_alert_under_threshold | 10초 미만 감김 → 알림 없음 |
| test_warning_at_10s | 10초 감김 → level=1 경고 |
| test_tap_trigger_at_20s | 20초 감김 → level=2 tap |
| test_reset_on_eyes_open | 눈 뜨면 리셋 |
| test_repeat_cycle | tap 후 재발동 |
| test_neck_alert_independent | 자세 알림과 독립 |
| test_event_latency_under_2s | 처리 시간 < 100ms |
| test_e2e_scenario (x3) | 3회 반복 성공 |

## 8. 완료 조건 체크리스트

- [x] 졸음 감지 → tap_desk 즉시 실행 E2E 경로 구현
- [x] focus 모드에서만 동작
- [x] LLM 우회 (규칙 기반 직접 트리거)
- [ ] 감지→동작 응답시간 2초 이내 (Jetson 실측 필요)
- [ ] 3회 연속 테스트 성공률 90% 이상 (Jetson 실측 필요)
- [ ] tap_desk eval 프로필 생성 (`config/lerobot/eval_tap_desk.env`)
