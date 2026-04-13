# 06. 웹 API & 대시보드

## 대시보드 핵심 기능 (8개)

| 기능 | 설명 |
|---|---|
| **긴급 정지 (E-Stop)** | 화면 상단 고정 빨간 버튼. 즉시 팔 중단 + 서보 토크 OFF |
| 모드 선택 | 집중/영화/게임/퇴근 모드 카드 원터치 전환 |
| 디지털 트윈 | D456 3D 맵 + URDF 기반 로봇팔 관절 실시간 시각화 |
| 로봇 상태 | 현재 두뇌(7B/14B), 팔 상태, 태스크, 모드 |
| 개인 누적 리포트 | 거북목/바른자세/집중 시간, 일별/주별 트렌드 |
| 물체 등록 관리 | 이름, 사진, 원래 자리 등록/수정/삭제 (음성 등록이 메인) |
| 카메라 뷰 | D456 + 손목캠 실시간 MJPEG 스트리밍 |
| 두뇌 전환 | 7B ↔ 14B ↔ Claude API 스왑 버튼 |

### 카메라 스트리밍 URL

| 카메라 | URL |
|---|---|
| D456 RGB | `http://{JETSON1_IP}:8080/video_feed/d456` |
| 손목캠 L | `http://{JETSON2_IP}:8080/video_feed/wrist_l` |
| 손목캠 R | `http://{JETSON2_IP}:8080/video_feed/wrist_r` |

> 프론트: `<img src="http://.../video_feed/d456">`로 수신

## 모드 전환

| mode | 음성 예시 | 로봇 동작 |
|---|---|---|
| `focus` | "공부할래", "집중 모드" | 정리 → 물병 앞으로 → 자세 감시 ON |
| `movie` | "영화 볼래", "넷플릭스" | 간식 앞으로 → 수건 덮기 → 감시 OFF |
| `game` | "게임 할래" | 불필요 치우기 → 음료 앞으로 |
| `leave` | "끝났어", "퇴근" | 전체 정리 → 수건 덮기 → 대기 |

트리거: 웹 원터치(메인) / 음성 자유 발화(LLM 의도 파악) / 자동 제안(시간 기반 TTS)

### POST /api/mode/switch

```json
{ "mode": "focus" }
```

Response:
```json
{
  "mode": "focus",
  "status": "switching",
  "task_queue": [
    { "action": "pick_and_place", "target_object": "obj_003", "arm": "L" },
    { "action": "push", "target_object": "obj_bottle", "arm": "R" }
  ],
  "settings": { "neck_alert_enabled": true, "drowsy_alert_enabled": true, "auto_cleanup_enabled": false },
  "tts_text": "집중 모드로 전환할게요!"
}
```

## 물체 등록 API

### POST /api/objects — 물체 등록

```json
{
  "name": "컵",
  "class_id": 0,
  "home_position": { "x": 0.40, "y": 0.10, "z": 0.05 },
  "displacement_threshold": 0.1,
  "auto_update_home": true
}
```

### GET /api/objects — 목록 조회

| 필드 | 설명 |
|---|---|
| `registered_method` | "preset" / "voice" / "quick" / "web" |
| `learning_status` | "unnecessary" / "pending" / "training" / "complete" |

### POST /api/objects/voice-register — 음성 등록 (메인 경로)

```json
{ "name": "텀블러", "trigger": "voice" }
```

### POST /api/objects/quick-register — 간편 등록

```json
{ "name": "태블릿 거치대" }
```

D456 자동 스캔 → 기존 물체와 비교 → 새 물체 후보 제시 → 선택 시 position_3d = home_position

### 원위치 자동 갱신 (auto_update_home)

| 조건 | 동작 |
|---|---|
| 물체 이탈 + 사용자 자리에 있음 + 10분 유지 | 새 위치를 home_position으로 갱신 |
| 물체 이탈 + 자리 비움 | 갱신 안 함 → 기존 원위치로 복구 |

## 로봇 상태 API

### GET /api/robot/status

```json
{
  "brain": { "provider": "jetson_7b", "model": "qwen2.5-7b-q4", "latency_ms": 850 },
  "arms": {
    "L": { "state": "idle", "current_task": null },
    "R": { "state": "executing", "current_task": "push_bottle" }
  },
  "perception": { "objects_count": 3, "person_detected": true, "neck_angle": 22.5, "focus_duration_min": 45 },
  "system": { "jetson1_mem_used_gb": 3.2, "jetson2_mem_used_gb": 6.8, "uptime_min": 45 }
}
```

## 긴급 정지 API

### POST /api/e-stop

```json
{ "source": "web" }
→ { "status": "e_stopped", "timestamp": "..." }
```

### POST /api/e-stop/resume

```json
{ "confirm": true }
→ { "status": "resuming", "steps": ["servo_torque_on", "homing", "idle"] }
```

## 두뇌 교체 API

### POST /api/brain/switch

```json
{ "provider": "remote", "url": "http://192.168.0.100:11434/api/generate", "model": "qwen2.5:14b-q4" }
```

## 자세 히스토리 (개발 우선순위 최하)

### GET /api/posture/history?date=2026-04-15

```json
{
  "date": "2026-04-15",
  "summary": { "good_posture_min": 180, "bad_posture_min": 45, "alerts_count": 3 }
}
```

## 프론트↔백엔드 개발 우선순위

| 순위 | 기능 | 이유 |
|---|---|---|
| 0 | E-Stop (REST + WebSocket) | 안전 필수 |
| 1 | 로봇 상태 (WebSocket) | 핵심 관제 |
| 2 | 모드 전환 (REST) | 시연 필수 |
| 3 | 디지털 트윈 (WebSocket) | 시연 임팩트 |
| 4 | 카메라 뷰 (MJPEG) | 시연 보조 |
| 5 | 물체 등록 (REST) | 자동 정리 전제 |
| 6 | 두뇌 전환 (REST) | 시연 3 |
| 7 | 누적 리포트 (REST) | 마지막 주차 |

## 환경변수 (.env)

```bash
# 네트워크
JETSON1_IP=192.168.1.1
JETSON2_IP=192.168.1.2
WS_PORT=8765

# 하드웨어 포트
BUSLINKER_L_PORT=/dev/ttyACM0
BUSLINKER_R_PORT=/dev/ttyACM1
WRIST_CAM_L_INDEX=0
WRIST_CAM_R_INDEX=1
D456_SERIAL=
```
