# Jabis API 계약 문서

> BE(FastAPI) ↔ 2호기(LeRobot/Python) 간 통신 규격
>
> 최종 수정일: 2026.04.14 (코드 일치성 검증: 2026.05.14)
>
> **⚠️ 코드 검증 후 정정 사항** (자세한 내용은 본문 ⚠️ 표기 참고):
> - BE↔2호기 통신은 **WebSocket 단일 경로** (`ws://J2:9000/ws`). REST 경로(`/robot/state`, `/robot/command` 등) 는 미존재. 2호기 server.py 에 존재하는 REST 는 `/health`, `/gpu/acquire`, `/gpu/release`, `/gpu/status` 4개뿐.
> - 카메라 스트림 URL: `/api/camera/*` 가 아닌 **`/api/vision/stream/{camera_id}`** (camera_id: `top`, `front`, `arm-left`, `arm-right`).
> - WS type `task_queue_update`, `proximity_alert`, `scan_result`, `trigger` 는 코드에 미구현 — 명세 잔재.
> - 미구현 엔드포인트: `/api/objects/register/*`, `/api/no-go-zones`, `/api/settings/*`, `/api/robot/task/control`, `/api/vision/grasp-hint/*`.

---

## 목차

1. [통신 구조 개요](#1-통신-구조-개요)
2. [공통 규격](#2-공통-규격)
   - 2.1 [공통 응답 래퍼](#21-공통-응답-래퍼)
   - 2.2 [WebSocket 메시지 래퍼](#22-websocket-메시지-래퍼)
   - 2.3 [실시간 영상 스트리밍 (MJPEG)](#23-실시간-영상-스트리밍-mjpeg)
   - 2.4 [영상 데이터 업로드 (Internal)](#24-영상-데이터-업로드-internal)
3. [로봇 상태 메시지 (2호기 → BE)](#3-로봇-상태-메시지-2호기--be)
4. [로봇 명령 메시지 (BE → 2호기)](#4-로봇-명령-메시지-be--2호기)
5. [REST API ↔ 2호기 매핑 테이블](#5-rest-api--2호기-매핑-테이블)
6. [에러 코드 및 응답 포맷](#6-에러-코드-및-응답-포맷)
7. [부록: WebSocket 메시지 타입 통합 가이드](#7-부록-websocket-메시지-타입-통합-가이드)
8. [자세 모니터링 API (1호기 → BE → FE)](#8-자세-모니터링-api-1호기--be--fe)

---

## 1. 통신 구조 개요

```
[1호기 머신]                              [2호기 머신]
 vision_to_server                          ┌────────────────────────────────────┐
 top_yolo_runner                           │  BE (be/app/main.py)               │
 main.py (wake/STT/LLM/TTS/LCD)            │   FastAPI 프로세스 ①  :8000        │
 voice/ws_publisher                        │                                    │
 llm/reason                                │  server.py (embedded/network/...)  │
       │                                   │   FastAPI 프로세스 ②  :9000        │
       └─── LAN 1Gbps ────────────────────►│   (로봇 서버 + WS 허브)             │
                                           │   ↑                                │
                                           │   └─ localhost WS (BE↔server.py)   │
                                           │                                    │
                                           │  policy_daemon, camera_daemon,     │
                                           │  Ollama :11434, dual-arm servo ... │
                                           └────────────────────────────────────┘
```

**핵심 포인트**:
- 본 문서에서 **"2호기"** 라고 부르는 것은 **로봇 측 프로세스 묶음** (server.py:9000 + policy_daemon + camera_daemon + Ollama + 서보). **BE 자체도 같은 물리 머신**(2호기 Jetson)에서 돌지만, 역할상 BE 는 "웹 API 계층", 2호기 server.py 는 "로봇 제어 계층" 으로 분리.
- **BE ↔ 2호기 server.py 통신**: localhost WebSocket 단일 채널 (`ws://127.0.0.1:9000/ws`). `be/app/core/jetson_bridge.py` 가 client 로 영구 접속. 모든 명령/상태가 `{type, data}` JSON 메시지로 단일 채널 위에서 흐름.
- **2호기 server.py 의 REST 엔드포인트는 4개뿐 (보조 용도)**:
  - `/health` — 헬스체크
  - `/gpu/acquire` / `/gpu/release` / `/gpu/status` — 1호기 OllamaReasoner 가 LLM 호출 전후 GPU 락 (BE 와 무관)
- **명령은 REST 가 아닌 WS** — BE 는 위 4개 외에 다른 REST 를 부르지 않음. 따라서 §5.1 매핑 테이블의 "2호기 엔드포인트" 컬럼은 모두 historical reference.
- **1호기**: 별도 물리 머신. LAN 으로 BE(:8000) 와 2호기 server.py(:9000) 양쪽에 접근.
- **ROS2 미사용**: LeRobot 이 Python 으로 직접 서보 제어.

---

## 2. 공통 규격

### 2.1 공통 응답 래퍼

모든 REST 응답은 아래 포맷을 따른다.

```json
{
  "code": 0,
  "message": "ok",
  "data": { ... }
}
```

| 필드 | 타입 | 설명 |
|------|------|------|
| `code` | `int` | 0이면 성공, 그 외 에러 코드 |
| `message` | `string` | 사람이 읽을 수 있는 메시지 |
| `data` | `object \| null` | 응답 데이터 (없으면 null) |

### 2.2 WebSocket 메시지 래퍼

```json
{
  "type": "메시지_타입",
  "timestamp": "2026-04-14T09:15:00.123Z",
  "data": { ... }
}
```

| 필드 | 타입 | 설명 |
|------|------|------|
| `type` | `string` | 메시지 종류 식별자<br>(**BE→FE 실사용**: `"joint_state"`, `"task_status"`, `"action_pending"`, `"perception"`, `"e_stop"`, `"e_stop_resume"`, `"mode_change"`, `"notification"`, `"log"`, `"posture"`, `"drowsiness"`, `"session_stats"`, `"heartbeat"`<br>**1호기→2호기 실사용**: `"perception"`(posture 포함), `"stt_command"`, `"e_stop"`, `"e_stop_resume"`, `"heartbeat"`<br>**2호기→BE**: `"joint_state"`, `"task_status"`, `"perception"`, `"status"`(→ mode_change 변환), `"mode_change"`, `"e_stop"`, `"e_stop_resume"`<br>**미사용/미구현 (계약 잔재)**: `"task_queue_update"`, `"proximity_alert"`, `"trigger"`, `"scan_result"`) |
| `timestamp` | `string` | ISO 8601 (ms 포함) |
| `data` | `object` | 메시지 본문 |

### 2.3 실시간 영상 스트리밍 (MJPEG)

FE에서 실시간 카메라 영상을 출력하기 위한 HTTP 스트리밍 엔드포인트입니다. 별도의 비디오 플레이어 없이 `<img>` 태그의 `src` 속성에 바로 연결하여 사용합니다.

- **Endpoint**: `GET /api/vision/stream/{camera_id}`
- **Camera IDs**:
  - `top`: 1호기 탑뷰 (책상 전체)
  - `front`: 1호기 정면 (사용자 자세 감지)
  - `arm-left`: 2호기 왼쪽 팔 카메라
  - `arm-right`: 2호기 오른쪽 팔 카메라
- **Format**: `multipart/x-mixed-replace; boundary=frame` (MJPEG)
- **사용 예시**:
  ```html
  <img src="http://localhost:8000/api/vision/stream/top" alt="Top View" />
  ```
- **참고**: 해당 채널에 영상 데이터가 업로드되지 않을 경우, 자동으로 "NO SIGNAL" 안내 화면이 송출됩니다.

### 2.4 영상 데이터 업로드 (Internal)

임베디드 기기(1호기/2호기)에서 백엔드로 실시간 영상을 전송할 때 사용하는 엔드포인트입니다.

- **Endpoint**: `POST /api/vision/upload/{camera_id}`
- **Method**: `POST`
- **Content-Type**: `multipart/form-data`
- **Body**: `file` (JPEG binary)

---

## 3. 로봇 상태 메시지 (2호기 → BE)

2호기에서 BE로 WebSocket을 통해 실시간 전송한다.

### 3.1 관절 상태 (joint_state)

디지털 트윈 렌더링용. 주기: **50ms (20Hz)**

```json
{
  "type": "joint_state",
  "timestamp": "2026-04-14T09:15:00.123Z",
  "data": {
    "left": {
      "angles": [0.0, -15.2, 30.1, -5.0, 10.3, -2.1],
      "gripper": 0.85
    },
    "right": {
      "angles": [0.0, 12.5, -28.3, 8.2, -6.7, 1.4],
      "gripper": 0.0
    }
  }
}
```

| 필드 | 타입 | 단위/값 | 설명 |
|:---|:---:|:---:|---|
| `type` | `string` | `"joint_state"` | 메시지 종류 식별자 |
| `timestamp` | `string` | ISO 8601 | 데이터 생성 시점 |
| `data.left/right` | `object` | - | 왼팔/오른팔 관절 데이터 |
| `angles` | `float[6]` | degree | **6관절 각도** (아래 순서 참조) |
| `gripper` | `float` | 0.0 ~ 1.0 | 집게 상태 (`0.0`: 닫힘, `1.0`: 최대 열림) |

> **angles 리스트 순서 (6-DOF):**
> 1. 어깨 회전 (Shoulder Pan)
> 2. 어깨 들기 (Shoulder Lift)
> 3. 팔꿈치 (Elbow)
> 4. 손목 회전 (Wrist 1)
> 5. 손목 꺾기 (Wrist 2)
> 6. 손목 비틀기 (Wrist 3)

### 3.2 태스크 상태 (task_status)

태스크 진행 상황 업데이트. 상태 변경 시 전송.

```json
{
  "type": "task_status",
  "timestamp": "2026-04-14T09:15:00.123Z",
  "data": {
    "task_id": "task_20260414_001",
    "action": "pick_and_place",
    "target_object": "컵",
    "arm": "left",
    "status": "complete",
    "result": "success",
    "progress": 1.0
  }
}
```

| 필드 | 타입 | 설명 |
|------|------|------|
| `task_id` | `string` | 태스크 고유 ID |
| `action` | `string` | 동작 종류 (아래 액션 목록 참조) |
| `target_object` | `string` | 대상 물체 이름 (기존 `target`) |
| `arm` | `string` | `"left"` \| `"right"` \| `"both"` |
| `status` | `string` | `"pending"` \| `"executing"` \| `"complete"` \| `"failed"` \| `"cancelled"` |
| `result` | `string` | 작업 완료 시점의 최종 결과 (`"success"` \| `"failed"`). **단, `executing` 중일 때는 `null` 또는 필드 생략** |
| `progress` | `float` | 0.0~1.0 진행률 |

### 3.3 태스크 큐 업데이트 (task_queue_update)

모드 전환 등 여러 태스크 순차 실행 시 전체 큐 상태 전송.

```json
{
  "type": "task_queue_update",
  "timestamp": "2026-04-14T09:15:00.123Z",
  "data": {
    "mode": "focus",
    "tasks": [
      { "index": 1, "action": "pick_and_place", "target": "컵", "status": "complete" },
      { "index": 2, "action": "push", "target": "물병", "status": "executing", "progress": 0.6 },
      { "index": 3, "action": "set_mode", "target": "neck_alert", "status": "pending" }
    ],
    "overall_progress": 0.5
  }
}
```

| 필드 | 타입 | 설명 |
|------|------|------|
| `mode` | `string` | 현재 로봇 모드 (`"idle"`, `"focus"`, `"movie"`, `"game"`, `"outing"`) |
| `tasks` | `array` | 대기/실행/완료된 태스크 전체 목록 |
| `tasks[].index` | `int` | 큐 내의 순서/인덱스 번호 |
| `tasks[].action` | `string` | 실행될 동작 종류 |
| `tasks[].target` | `string` | 대상 물체 |
| `tasks[].status` | `string` | 개별 태스크 상태 (`"pending"`, `"executing"`, `"complete"`, `"failed"`) |
| `overall_progress` | `float` | 전체 큐의 진행률 종합 (0.0 ~ 1.0) |

### 3.4 액션 대기 알림 (action_pending)

자율 트리거 판단 후 실행 전 3초 유예 알림. 웹에서 토스트 + 취소 버튼 표시용.

```json
{
  "type": "action_pending",
  "timestamp": "2026-04-14T10:30:00.000Z",
  "data": {
    "task_id": "task_20260414_002",
    "action": "push",
    "target_object": "물병",
    "reason": "거북목 30° 30분 지속 감지",
    "arm": "right",
    "tts_text": "물병을 밀겠습니다",
    "priority": 1,
    "countdown_sec": 3
  }
}
```

| 필드 | 타입 | 설명 |
|------|------|------|
| `task_id` | `string` | 생성된 태스크 고유 ID |
| `action` | `string` | 수행할 동작 종류 |
| `target_object` | `string` | 대상 물체 이름 |
| **`reason`** | `string` | **로봇이 자율 판단을 내린 원인/이유 (웹 대시보드 팝업 설명용)** |
| `arm` | `string` | `"left"` \| `"right"` \| `"both"` |
| **`tts_text`** | `string` | **동작 시작 전 로봇 스피커로 출력할 실제 음성 대사** |
| `priority` | `int` | 겹치는 태스크 처리용 우선순위 |
| `countdown_sec` | `int` | 자동 실행까지 대기하는 시간(초) |

---

## 4. 로봇 명령 메시지 (BE → 2호기)

BE에서 2호기로 REST API 호출로 전달한다.

### 4.1 액션 명령

**`POST /robot/command`**

```json
{
  "action": "pick_and_place",
  "target": "컵",
  "arm": "left",
  "params": {
    "destination": "원위치",
    "speed_limit": 1.0
  }
}
```

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| `action` | `string` | O | 실행할 동작 (아래 액션 카테고리 참조) |
| `target` | `string` | O | 대상 물체 |
| `arm` | `string` | X | `"left"` \| `"right"` \| `"both"` (미지정 시 2호기 판단) |
| `params` | `object` | X | 동작별 추가 파라미터 |
| `params.destination` | `string` | X | 목적지 (pick_and_place 시) |
| `params.speed_limit` | `float` | X | 속도 배율 0.0~1.0 (fragile 물체 시 0.5) |
| `params.policy_name` | `string` | X | custom 액션 시 사용할 학습된 정책 이름 |
| `params.description` | `string` | X | custom 액션 설명 (웹 UI 표시용) |

**액션 카테고리:**

기본 제공 카테고리와 `custom`을 통한 확장을 지원한다.

- **LLM(올라마)은 기본 카테고리만 선택 가능** — 검증 하네스에서 기본 카테고리 외 출력은 거부됨
- **`custom`은 LLM 판단용이 아님** — 개발자가 새 ACT 정책을 학습한 뒤 수동 등록하거나, 웹 관리자 화면에서 추가하는 용도
- 새로운 정책 추가 시 BE/FE 코드 수정 없이 `custom` + `policy_name`으로 호출 가능

| action | 설명 | arm 기본값 | 예시 |
|--------|------|-----------|------|
| `pick_and_place` | 물체를 집어서 이동 | 자동 판단 | 컵 정리, 가방에 물건 넣기 |
| `push` | 물체를 밀기 | 자동 판단 | 물병을 사용자 앞으로 |
| `mount` | 거치/부착 | 자동 판단 | 폰 거치대에 부착 |
| `tap` | 두드리기 | 자동 판단 | 졸음 깨우기 |
| `cover` | 덮기 (bimanual) | `both` | 키보드에 수건 덮기 |
| `uncover` | 걷기 (bimanual) | `both` | 수건 걷기 |
| `pour` | 따르기 | 자동 판단 | 물 따르기 |
| `home` | 홈 포지션 복귀 | `both` | — |
| `speak_only` | 물리 동작 없이 TTS만 | — | 보호 물체 거부 시 |
| `custom` | 학습된 커스텀 정책 실행 | 자동 판단 | 새로 학습한 동작 |

**custom 액션 예시:**

```json
{
  "action": "custom",
  "target": "폰",
  "params": {
    "policy_name": "phone_mount_v2",
    "description": "폰 거치대에 부착"
  }
}
```

**응답:**

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "task_id": "task_20260414_003"
  }
}
```

### 4.2 긴급 정지 / 복귀

#### 긴급 정지

**`POST /robot/e-stop`**

요청 본문 없음. 호출 즉시 긴급 정지 실행 (서보 토크 OFF, 태스크 큐 전체 취소).

**응답:**

```json
{
  "code": 0,
  "message": "e_stop executed",
  "data": null
}
```

#### 긴급 정지 복귀

**`POST /robot/e-stop/resume`**

요청 본문 없음. 서보 토크 ON, 홈 포지션 복귀.

**응답:**

```json
{
  "code": 0,
  "message": "e_stop resumed",
  "data": null
}
```

**resume 호출 경로:**
- **음성**: "복귀" → 1호기 키워드 감지 → 2호기 `/robot/e-stop/resume` 직접 호출
- **웹**: 대시보드 복귀 버튼 → BE `/api/robot/e-stop/resume` → 2호기 `/robot/e-stop/resume`

**참고:**
- E-Stop 이벤트(정지/복귀 모두)는 동작 이력에 반드시 기록된다.
- 정지 후 resume을 호출하기 전까지 로봇은 정지 상태를 유지한다.
```

### 4.3 액션 승인/취소

**`POST /robot/action-confirm`**

```json
{
  "task_id": "task_20260414_002",
  "decision": "cancel"
}
```

| 필드 | 타입 | 설명 |
|------|------|------|
| `task_id` | `string` | action_pending으로 받은 태스크 ID |
| `decision` | `string` | `"cancel"` \| `"confirm"` |

### 4.4 태스크 제어

**`POST /robot/task/control`**

```json
{
  "task_id": "task_20260414_003",
  "action": "pause"
}
```

| action 값 | 설명 |
|-----------|------|
| `pause` | 현재 태스크 일시 정지 |
| `resume` | 일시 정지 해제 |
| `skip` | 현재 태스크 건너뛰기 |
| `cancel_all` | 큐 전체 취소 |

---

## 5. REST API ↔ 2호기 매핑 테이블

### 5.1 웹 → BE → 2호기 (명령 방향)

> ⚠️ **"2호기 엔드포인트" 컬럼은 폐기 명세** — 실제 2호기 server.py 에는 `/health`, `/gpu/acquire`, `/gpu/release`, `/gpu/status` 만 존재. BE 가 2호기로 명령 보낼 때는 항상 **WS payload `{type:"command", data:{action, target, ...}}`** (jetson_bridge.send_message). 컬럼 값은 historical reference 로만 본다.

#### 상태 확인

| BE 엔드포인트 | 메서드 | 2호기 처리 | 설명 |
|--------------|--------|------------|------|
| `/api/robot/health` | GET | jetson_bridge 연결 상태 조회 (2호기 호출 X) | BE와 2호기 WS 연결 상태 |
| `/api/robot/state` | GET | state_manager 인메모리 dump (2호기 호출 X) | 현재 전체 상태 스냅샷 |

`/api/robot/health` 응답:

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "connected": true,
    "uptime_sec": 3600
  }
}
```

| 필드 | 타입 | 설명 |
|------|------|------|
| `connected` | `bool` | BE와 2호기간의 웹소켓 연결 상태 |
| `uptime_sec` | `int` | 2호기 연결 후 유지된 시간(초) |

`/api/robot/state` 응답:

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "mode": "focus",
    "brain": "local",
    "connection": "connected",
    "current_task": "pick_and_place_laptop",
    "joint_state": { "left": { ... }, "right": { ... } },
    "task_queue": [ ... ],
    "e_stopped": false,
    "timestamp": "2026-04-27T10:00:00.000Z"
  }
}
```

| 필드 | 타입 | 설명 |
|------|------|------|
| `mode` | `string` | 현재 활성화된 모드 (`"idle"`, `"focus"`, `"movie"`, `"game"`, `"outing"`) |
| `brain` | `string` | 의사결정 주체 (`"local"`: Jetson 탑재 LLM, `"cloud"`: 외부 LLM API) |
| `connection` | `string` | 로봇 연결 상태 (`"connected"`, `"disconnected"`) |
| `current_task` | `string` | 현재 수행 중인 태스크의 `action` (대기 중이면 `null`) |
| `joint_state` | `object` | 관절 상태 (웹소켓의 joint_state 데이터 구조와 동일) |
| `task_queue` | `array` | 대기 중인 태스크 목록 (웹소켓의 task_queue 데이터 구조와 동일) |
| `e_stopped` | `bool` | 긴급 정지 발동 여부 |
| `timestamp` | `string` | 상태 조회 시점 (ISO 8601) |

#### 로봇 제어

> **동시 명령 처리 정책**: 태스크 실행 중 새 명령이 들어오면 큐에 추가(대기)된다. 단, E-Stop은 큐 무시하고 즉시 실행된다.

| BE 엔드포인트 | 메서드 | 2호기 전달 | 설명 |
|--------------|--------|------------|------|
| `/api/robot/command` | POST | WS `{type:"command", data:{action, target, arm, params}}` | 액션 명령 |
| `/api/robot/e-stop` | POST | WS `{type:"e_stop", data:{...}}` | 긴급 정지 |
| `/api/robot/e-stop/resume` | POST | WS `{type:"e_stop_resume", data:{...}}` | 정지 복귀 |
| `/api/robot/action-confirm` | POST | (DB status 갱신 + WS command) | 액션 승인/취소 |
| `/api/robot/task/control` | POST | ⚠️ **미구현** (계약 잔재) | 일시정지/건너뛰기/중단 |

#### 모드

| BE 엔드포인트 | 메서드 | 2호기 전달 | 설명 |
|--------------|--------|------------|------|
| `/api/robot/mode` | GET | (BE `_current_mode` 캐시 반환) | 현재 모드 조회 |
| `/api/robot/mode` | POST | WS `{type:"command", data:{action:"mode_switch", target:mode}}` | 모드 전환 |
| `/api/robot/command` (action=`mode_switch`) | POST | 위와 동일 (음성 경로) | 음성 mode_switch ⚠️ `/api/robot/mode` 와 일부 처리 비일관 |

**모드 목록 (고정):**

| 구현 우선순위 | mode 값 | 설명 | 태스크 큐 |
|-------------|---------|------|----------|
| 1 | `outing` | 외출 모드 | 책상 자동 정리, 자동차 키/이어폰/휴대폰을 책상 끝으로 모아주기 |
| 2 | `focus` | 집중 모드 | 키보드/마우스 바로 쓸 수 있게 초기 세팅, 집중 타이머 시작, 거북목/졸음 감시 ON |
| 3 | `movie` | 영화 모드 | 키보드 치워주기, 키보드 수건 덮기 |
| 4 | `game` | 게임 모드 | 게이밍 마우스로 교체(갖다주기), 키보드 게임용 세팅 |

> **시연 순서**: 집중 → 영화 → 게임 (외출 모드는 구현 우선이지만 시연에서는 제외)

#### 물체

웹에서 물체의 안전 플래그(protected, fragile 등)를 수정하면, BE가 DB에 저장한 뒤 2호기에 동기화한다. 2호기의 검증 하네스가 이 플래그를 참조하여 액션을 허용/거부하므로, 플래그 변경 시 반드시 2호기에 반영되어야 한다.

| BE 엔드포인트 | 메서드 | 2호기 전달 | 설명 |
|--------------|--------|------------|------|
| `/api/objects` | GET | — | 등록된 물체 목록 조회 (BE DB) ✅ |
| `/api/objects` | POST | ⚠️ 2호기 sync 미구현 — BE DB 만 저장 | 물체 수동 등록 |
| `/api/objects/{id}` | PUT | ⚠️ 2호기 sync 미구현 | 물체 플래그 수정 |
| `/api/objects/{id}` | DELETE | — | 물체 삭제 ✅ |
| `/api/objects/capture/{mode}` | POST | (현재 perception 의 모든 물체를 mode 별 home 으로 일괄 저장) | 비전 기반 교시 ✅ |
| `/api/vision/perception` | GET | — | 1호기 YOLO 최신 결과 (LATEST_PERCEPTION 메모리 캐시) ✅ |

#### 물체 등록 세션 (1호기 카메라 학습)

> ⚠️ **본 절 전체 미구현 (계약 잔재)**. 실제 물체 등록은 FE 의 디지털 트윈에서 detection box 클릭 → `ObjectRegisterPopup` → `POST /api/objects` 한방으로 처리. 별도 세션 없음.

| BE 엔드포인트 | 메서드 | 상태 | 설명 |
|--------------|--------|------|------|
| `/api/objects/register/start` | POST | ⚠️ 미구현 | (계획만 존재) |
| `/api/objects/register/{id}/status` | GET | ⚠️ 미구현 | |
| `/api/objects/register/{id}/confirm` | POST | ⚠️ 미구현 | |

#### 모드별 원위치

| BE 엔드포인트 | 메서드 | 연동 | 설명 |
|--------------|--------|--------|------|
| `/api/objects/{id}/positions` | GET | — | 물체의 모드별 홈 위치 전체 조회 |
| `/api/objects/{id}/positions/{mode}` | PUT | — | 특정 모드일 때 해당 물체가 정리되어야 할 위치 지정 |

#### 금지 구역 (No-Go Zone)

> ⚠️ **본 절 전체 미구현 (계약 잔재)**. BE 에 `/api/no-go-zones` 라우터 없음.

| BE 엔드포인트 | 메서드 | 상태 | 설명 |
|--------------|--------|------|------|
| `/api/no-go-zones` | GET | ⚠️ 미구현 | (계획만 존재) |
| `/api/no-go-zones` | POST | ⚠️ 미구현 | |
| `/api/no-go-zones/{id}` | DELETE | ⚠️ 미구현 | |

#### 설정 (→ 1호기)

> ⚠️ **본 절 전체 미구현 (계약 잔재)**. 1호기 설정은 현재 `host.local.env` / `posture_thresholds.yaml` 등 파일로만 관리. REST 미노출.

| BE 엔드포인트 | 메서드 | 상태 | 설명 |
|--------------|--------|------|------|
| `/api/settings/keywords` | GET/POST | ⚠️ 미구현 | (파일 기반: voice/hotwords_*.txt) |
| `/api/settings/thresholds` | GET/PUT | ⚠️ 미구현 | (파일 기반: config/posture_thresholds.yaml) |
| `/api/settings/tts` | GET/PUT | ⚠️ 미구현 | (파일 기반: tts/cache_manifest.py) |

#### 이력

| BE 엔드포인트 | 메서드 | 설명 |
|--------------|--------|------|
| `/api/history` | GET | 동작 이력 조회 (날짜, type 등 선택 필터) |
| `/api/history/summary` | GET | 요약 통계 |
| `/api/history/export` | GET | CSV 다운로드 |
| `/api/history/posture` | GET | 시간대별 자세 이력 조회 (N분 단위 집계) |
| `/api/history/posture/summary` | GET | 일별 자세 요약 조회 (비율, 감지 횟수 등) |

#### 자세 모니터링

| BE 엔드포인트 | 메서드 | 전달 방향 | 설명 |
|--------------|--------|----------|------|
| `/api/posture/update` | POST | 1호기 → BE | 1호기가 프레임당 자세 데이터 push |
| `/api/posture/current` | GET | BE → FE | 현재 자세 상태 스냅샷 조회 |

#### 두뇌 전환

| BE 엔드포인트 | 메서드 | 설명 |
|--------------|--------|------|
| `/api/brain/switch` | POST | LLM 엔진 전환 (현재는 local 고정, cloud 대비 stub) |

#### 비전 파지 힌트

> ⚠️ **미구현 (계약 잔재)**. ACT 정책이 학습 시점에 파지 자세를 함께 학습하므로 별도 hint API 불필요해진 것으로 보임.

| BE 엔드포인트 | 메서드 | 상태 | 설명 |
|--------------|--------|------|------|
| `/api/vision/grasp-hint/{id}` | GET | ⚠️ 미구현 | (ACT 가 처리) |

#### 카메라 스트림 (MJPEG)

> ⚠️ 실 코드는 본 절의 URL 이 아닌 `/api/vision/stream/{camera_id}` 사용 (이미 §2.3 정의). 아래 표는 폐기.
>
> 카메라 영상 송출 경로 (현행):
> - **D405 Front** (1호기): vision_to_server 가 BE 의 `POST /api/vision/upload/front` 로 5fps JPEG 업로드 → FE 는 `GET /api/vision/stream/front`
> - **D456 Top** (2호기): top_yolo_runner(1호기, ws://2호기:8001/camera/top 구독) 가 YOLO 후 `POST /api/vision/upload/top` → FE `GET /api/vision/stream/top`
> - **Wrist L/R** (2호기): wrist_to_server 가 `POST /api/vision/upload/{arm-left|arm-right}` → FE `GET /api/vision/stream/{arm-left|arm-right}`

| 폐기된 엔드포인트 (사용 금지) | 실제 엔드포인트 |
|------------------------------|-----------------|
| `/api/camera/main` | `/api/vision/stream/top` 또는 `/api/vision/stream/front` |
| `/api/camera/wrist-left` | `/api/vision/stream/arm-left` |
| `/api/camera/wrist-right` | `/api/vision/stream/arm-right` |

> FE 에서는 `<img src="http://BE_HOST:8000/api/vision/stream/top">` 형태로 연결.

### 5.2 2호기 → BE → 웹 (상태 방향)

| 2호기 데이터 | 전송 방식 | BE → 웹 전달 | 설명 |
|-------------|-----------|-------------|------|
| 관절 상태 | WebSocket `joint_state` | WebSocket 릴레이 | 디지털 트윈 (20Hz) |
| 태스크 상태 | WebSocket `task_status` | WebSocket 릴레이 | 개별 태스크 진행률 |
| 태스크 큐 | WebSocket `task_queue_update` | WebSocket 릴레이 | 전체 큐 상태 |
| 액션 대기 알림 | WebSocket `action_pending` | WebSocket 릴레이 | 3초 유예 알림 |
| 동작 이력 | `GET /robot/history` | `GET /api/history` | REST 조회 |

### 5.3 1호기 → 2호기 (센서/인식 방향)

> BE를 거치지 않는 직접 통신 (LAN)
> **(업데이트)** 실시간 저지연 처리를 위해 기존 REST API(`POST`) 방식에서 **WebSocket (`type` 기반 라우팅)** 방식으로 아키텍처가 전면 업그레이드되었습니다.

| 1호기 데이터 | 전송 방식 (WebSocket `type`) | 설명 |
|-------------|----------------------------|------|
| STT 결과 | `"type": "stt_command"` | 음성 → 텍스트 변환 결과 |
| 물체 감지 | `"type": "perception"` | YOLO 감지 물체 목록 + 3D 좌표 스냅샷 (15초 주기, posture 포함) |
| 사람 접근 알림 | `"type": "proximity_alert"` | 거리별 사람 접근 여부 알림 |
| 자세/졸음 트리거 | `"type": "trigger"` | 거북목, 졸음, 자리비움 등 위험 자세 감지 |
| E-Stop (음성) | `"type": "e_stop"` | "멈춰" 긴급 키워드 감지 시 즉달 |
| E-Stop 복귀 (음성) | `"type": "e_stop_resume"` | "복귀해" 키워드 감지 시 전송 |
| 스캔 응답 | `"type": "scan_result"` | 2호기 탐색 요청에 대한 스캔 결과 |

#### perception 메시지 objects 필드 스키마

```json
{
  "type": "perception",
  "timestamp": "2026-04-29T10:30:00.123Z",
  "objects": [
    {
      "object_id": "obj_001",
      "name": "컵",
      "confidence": 0.92,
      "position_3d": {"x": 0.10, "y": 0.05, "z": 0.65},
      "size_3d": {"h": 0.05},
      "is_displaced": false
    }
  ],
  "posture": {
    "forward_offset_m": 0.031,
    "neck_duration_min": 0,
    "main_status": "warning",
    "cva_mp_mean_deg": 54.3
  }
}
```

| 필드 | 타입 | 설명 |
|------|------|------|
| `position_3d` | `{x,y,z} \| null` | 카메라 원점 기준 3D 좌표 (m) |
| `size_3d` | `{h} \| null` | 물체 높이. `h = cam_h - z` (m). depth 미측정 시 null |
| `posture.main_status` | `string` | `normal` \| `warning` \| `turtle_neck` \| ... |
| `posture.cva_mp_mean_deg` | `float` | CVA 평균 각도 (°) |

---

## 6. 에러 코드 및 응답 포맷

### 6.1 에러 코드 체계

| 범위 | 카테고리 | 설명 |
|------|---------|------|
| `0` | 성공 | 정상 처리 |
| `1000~1099` | 로봇 하드웨어 | 서보, 그리퍼, 통신 |
| `1100~1199` | 로봇 동작 | 실행 실패, 그립 실패, 충돌 |
| `1200~1299` | 안전 | 보호 물체, 금지 구역, 접근 감지 |
| `2000~2099` | 비전/센서 | 카메라, 감지 실패 |
| `3000~3099` | LLM/판단 | 추론 실패, 검증 거부 |
| `4000~4099` | 통신 | 타임아웃, 연결 끊김 |
| `9000~9099` | 시스템 | 내부 오류 |

### 6.2 주요 에러 코드

| 코드 | 이름 | 설명 | HTTP |
|------|------|------|------|
| `0` | `OK` | 성공 | 200 |
| `1100` | `GRIP_FAILED` | 물체 그립 실패 | 200 |
| `1101` | `MOTION_TIMEOUT` | 동작 시간 초과 | 200 |
| `1102` | `COLLISION_DETECTED` | 팔 간 충돌 감지 | 200 |
| `1200` | `PROTECTED_OBJECT` | 보호 설정된 물체 | 200 |
| `1201` | `NO_GO_ZONE` | 금지 구역 진입 거부 | 200 |
| `1202` | `PROXIMITY_STOP` | 사람 접근으로 정지 | 200 |
| `2000` | `OBJECT_NOT_FOUND` | 대상 물체 미감지 | 200 |
| `2001` | `CAMERA_ERROR` | 카메라 연결 실패 | 200 |
| `3000` | `LLM_PARSE_FAILED` | LLM 응답 파싱 실패 | 200 |
| `3001` | `VALIDATION_REJECTED` | 검증 하네스 거부 | 200 |
| `4000` | `ROBOT_TIMEOUT` | 2호기 응답 없음 | 504 |
| `4001` | `ROBOT_DISCONNECTED` | 2호기 연결 끊김 | 503 |
| `9000` | `INTERNAL_ERROR` | 내부 서버 오류 | 500 |

### 6.3 에러 응답 예시

```json
{
  "code": 1200,
  "message": "보호 설정된 물체입니다: 노트북",
  "data": {
    "object_id": "obj_laptop",
    "action_attempted": "pick_and_place",
    "fallback": "speak_only"
  }
}
```

```json
{
  "code": 1100,
  "message": "물체 그립 실패 (1/3 재시도)",
  "data": {
    "task_id": "task_20260414_003",
    "retry_count": 1,
    "max_retries": 3
  }
}
```

---

## 부록: 물체 속성 포맷

`PUT /api/objects/{object_id}` 및 `POST /robot/objects/sync`에서 사용.

```json
{
  "object_id": "obj_laptop",
  "name": "노트북",
  "flags": {
    "protected": true,
    "fragile": false,
    "temporary": false,
    "heavy": false
  }
}
```

| 플래그 | 타입 | 기본값 | 효과 |
|--------|------|--------|------|
| `protected` | `bool` | `false` | 해당 물체 대상 action 전부 거부 |
| `fragile` | `bool` | `false` | speed_limit: 0.5 강제 적용 |
| `temporary` | `bool` | `false` | 자동 정리 대상에서 제외 |
| `heavy` | `bool` | `false` | 단팔 action 거부, bimanual만 허용 |

---

## 변경 이력

| 날짜 | 변경 내용 |
|------|----------|
| 2026.04.14 | API 계약 문서 초안 — 상태/명령 포맷, 매핑 테이블, 에러 코드 |
| 2026.04.14 | robot_mode 제거 (task_status로 통합), 액션 카테고리 + custom 확장 구조 도입 |
| 2026.04.14 | pre_action → action_pending/action-confirm 네이밍 변경, e-stop/resume 엔드포인트 분리 |
| 2026.04.14 | 시나리오 리뷰 반영 — health/state, 물체 등록/감지, 동시 명령 정책 추가 |
| 2026.04.27 | 물체 등록 세션, 모드별 원위치, 상세 WS 타입 가이드 추가 |
| 2026.04.29 | 자세 모니터링 API 추가 (섹션 8) — PostureEngine 기반 거북목/자세 데이터 push/조회 |
| 2026.04.29 | perception objects에 `size_3d.h` 추가 (cam_h - z, D456 탑뷰 기준 물체 높이), posture 필드 스키마 확정 |

---

## 7. 부록: WebSocket 메시지 타입 통합 가이드

### 7.1 BE → FE (브라우저/대시보드 수신용)
FE는 `ws://BE_HOST:8000/ws` 하나에 연결 후, `type` 필드로 메시지를 구분하여 처리합니다.

| `type` | 데이터 출처 | 용도 | FE 처리 예시 |
|:---:|---|---|---|
| `joint_state` | 2호기 | 관절 각도 실시간 수신 | 3D 디지털 트윈 모델 업데이트 |
| `task_status` | 2호기 | 개별 태스크 진행률 | 프로그레스 바 갱신 |
| `task_queue_update` | 2호기 | 전체 태스크 큐 상태 | 대기 목록 리스트 갱신 |
| `perception` | 1호기 | YOLO 인식 결과 | 3D 뷰 위에 물체 아이콘/박스 표시 |
| `e_stop` | 1/2호기 | 긴급 정지 이벤트 발생 | 화면 상단 빨간 경고창 표시 |
| `heartbeat` | BE | 연결 생존 확인 | `{"data": {"uptime_sec": 120}}` 형식 유지 |
| `posture` | 1호기 | 자세 판정 결과 실시간 수신 | 거북목 경고 배너 / 자세 점수 업데이트 |

---

### 7.2 1호기 → 2호기 (인식/트리거 전송용)
1호기(센서부)가 로컬 LAN 내 2호기(로봇부)에게 직접 전송하는 데이터입니다.

| `type` | 용도 | 설명 |
|:---:|---|---|
| `stt_command` | 음성 명령 전달 | 변환된 텍스트 원문 전송 |
| `perception` | 시각 인식 데이터 | YOLO 감지 물체 및 3D 좌표 스냅샷 |
| `proximity_alert` | 사람 접근 경고 | 거리(Near/Far) 기반 접근 알림 |
| `trigger` | 자세/졸음 트리거 | 거북목, 졸음, 자리비움 감지 신호 |
| `e_stop` | 음성 긴급정지 | "멈춰" 키워드 감지 시 전송 |
| `scan_result` | 탐색 응답 | 2호기의 물체 탐색 요청에 대한 응답 |

---

## 8. 자세 모니터링 API (1호기 → BE → FE)

> 1호기의 `PostureEngine`(D405 + YOLOv8-pose + MediaPipe)이 프레임당 판정한 자세 결과를 BE에 push하고, FE가 REST로 조회하거나 WebSocket으로 실시간 수신하는 구조.

### 8.1 자세 데이터 push (1호기 → BE)

**`POST /api/posture/update`**

1호기가 매 프레임(또는 상태 변화 시) 호출한다.

**요청 본문:**

```json
{
  "timestamp": "2026-04-29T09:00:00.000Z",
  "main_status": "turtle_neck",
  "main_mode": "delta",
  "pitch_deg": 28.5,
  "cva_mp_mean_deg": 52.3,
  "lean_deg": 3.1,
  "delta_pitch": 15.2,
  "delta_cva": 8.7,
  "calibrated": true
}
```

| 필드 | 타입 | 설명 |
|------|------|------|
| `timestamp` | `string` | ISO 8601, 프레임 캡처 시점 |
| `main_status` | `string` | `normal` \| `warning` \| `turtle_neck` \| `posture_lean` \| `yaw_invalid` \| `distance_invalid` \| `invalid` |
| `main_mode` | `string` | 판정 근거: `delta` (baseline 대비) \| `abs` (절대값) \| `lean` \| `yaw` \| `dist` |
| `pitch_deg` | `float \| null` | 머리 숙임 각도 (°). 감지 실패 시 null |
| `cva_mp_mean_deg` | `float \| null` | CVA 평균 각도 (°). 거북목 주 지표 |
| `lean_deg` | `float \| null` | 몸통 기울기 각도 (°) |
| `delta_pitch` | `float \| null` | baseline 대비 pitch 변화량 (°). 캘리브레이션 전 null |
| `delta_cva` | `float \| null` | baseline 대비 CVA 변화량 (°). 캘리브레이션 전 null |
| `calibrated` | `bool` | baseline 캘리브레이션 완료 여부 |

**응답:**

```json
{
  "code": 0,
  "message": "ok",
  "data": null
}
```

---

### 8.2 현재 자세 상태 조회 (FE → BE)

**`GET /api/posture/current`**

FE 대시보드에서 최신 자세 스냅샷을 조회한다.

**응답:**

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "timestamp": "2026-04-29T09:00:00.000Z",
    "main_status": "turtle_neck",
    "main_mode": "delta",
    "pitch_deg": 28.5,
    "cva_mp_mean_deg": 52.3,
    "lean_deg": 3.1,
    "delta_pitch": 15.2,
    "delta_cva": 8.7,
    "calibrated": true,
    "stale": false
  }
}
```

| 필드 | 타입 | 설명 |
|------|------|------|
| (위 push 필드 동일) | | |
| `stale` | `bool` | 마지막 update 수신 후 3초 초과 시 `true` (1호기 연결 끊김 의심) |

> 1호기에서 데이터를 아직 받지 못한 경우 `data: null` 반환.

---

### 8.3 WebSocket 실시간 자세 알림 (BE → FE)

BE는 `main_status`가 변경될 때마다 WS로 FE에 브로드캐스트한다.

```json
{
  "type": "posture",
  "timestamp": "2026-04-29T09:00:00.000Z",
  "data": {
    "main_status": "turtle_neck",
    "pitch_deg": 28.5,
    "cva_mp_mean_deg": 52.3,
    "delta_pitch": 15.2,
    "delta_cva": 8.7
  }
}
```

> **FE 처리**: `main_status`가 `warning` 또는 `turtle_neck`일 때 상단 경고 배너 표시. `normal` 복귀 시 자동 해제.

---

### 8.4 자세 이력 조회 API

**`GET /api/history/posture`**

특정 날짜의 자세 상태를 N분 단위로 집계하여 반환한다.

**Query Parameters:**
- `date` (string, 필수): YYYY-MM-DD 형식 (예: "2026-04-29")
- `interval_minutes` (int, 선택): 집계 단위 분 (기본값: 5)

**응답:**
```json
{
  "code": 0,
  "message": "ok",
  "data": [
    { "time": "09:00", "status": "good", "neckAngle": 12.5 },
    { "time": "09:05", "status": "warning", "neckAngle": 25.1 },
    { "time": "09:10", "status": "bad", "neckAngle": 33.2 }
  ]
}
```

---

**`GET /api/history/posture/summary`**

특정 날짜의 자세 통계 요약을 반환한다.

**Query Parameters:**
- `date` (string, 필수): YYYY-MM-DD 형식 (예: "2026-04-29")

**응답:**
```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "good_posture_ratio": 85.5,
    "turtle_neck_count": 3,
    "worst_time_range": "14:00~15:00"
  }
}
```

---

### 8.5 `main_status` 값 정의

| 값 | 의미 | FE 표시 |
|----|------|--------|
| `normal` | 정상 자세 | 초록 아이콘 |
| `warning` | 경고 (임계값 근접) | 노란 아이콘 |
| `turtle_neck` | 거북목 판정 | 빨간 배너 |
| `posture_lean` | 몸통 기울기 과다 | 주황 아이콘 |
| `yaw_invalid` | 고개 돌림 — 자세 판정 보류 | 회색 아이콘 |
| `distance_invalid` | 카메라 거리 벗어남 | 회색 아이콘 |
| `invalid` | pose 미검출 | 회색 아이콘 |

