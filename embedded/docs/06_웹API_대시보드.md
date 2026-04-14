# 06. 웹 API & 대시보드

담당: **오창민** (FE 80SP) + **박소연/김강연** (BE)

## 1. 프론트엔드 스택

| 기술 | 용도 |
|---|---|
| React + Vite | 기반 프레임워크 |
| Zustand | 전역 상태 (robot.d.ts 타입 정의) |
| Tailwind v4 + shadcn | 스타일 |
| Axios | REST API 클라이언트 |
| WebSocket | 실시간 상태 수신 |
| Three.js (R3F) | 3D 디지털 트윈 |
| urdf-loader | SO-ARM101 URDF 렌더링 |
| Recharts | 자세 히스토리 차트 |

## 2. FE 개발 우선순위

| 순위 | 기능 | Week |
|---|---|---|
| 0 | **E-Stop WS + REST** | 1~2 |
| 1 | Zustand 전역 상태 + 타입 | 1 |
| 2 | 로봇 상태 텔레메트리 (WS) | 2 |
| 3 | 모드 + 두뇌 전환 UI | 2 |
| 4 | R3F Canvas + URDF 마운트 | 3 |
| 5 | 관절 실시간 바인딩 (WS) | 4 |
| 6 | 물체 등록 CRUD UI | 5 |
| 7 | 자세 히스토리 차트 | 6 |
| 8 | 랜딩 페이지 + 시연 QA | 7 |

## 3. REST API 엔드포인트

### E-Stop

```
POST /api/e-stop
→ { "status": "stopped" }

POST /api/e-stop/resume
→ { "status": "resumed" }
```

### 두뇌 전환

```
POST /api/brain/switch
Body: { "provider": "local" | "galaxy" | "claude" }
→ { "provider": "galaxy", "model": "llama3.1:14b", "status": "switched" }
```

### 모드 전환

```
POST /api/mode/switch
Body: { "mode": "focus" | "movie" | "game" | "off" }
→ { "mode": "focus", "status": "activated", "task_queue": [...] }
```

### 물체 등록 CRUD

```
GET    /api/objects          → 전체 등록 물체 목록
POST   /api/objects/register → 새 물체 등록 (D456 자동 촬영 or 수동)
PUT    /api/objects/{id}     → 원위치 갱신
DELETE /api/objects/{id}     → 등록 해제

POST /api/objects/voice-register
Body: { "trigger": "learn" | "capture", "obj_name": "my_mug" }
```

### 자세 히스토리

```
GET /api/posture/history?period=day|week
→ { "records": [{ "timestamp": "...", "bad_ratio": 0.34, "alert_count": 2 }] }
```

### 카메라 스트리밍

```
GET /video_feed/top_view    → D456 RGB MJPEG
GET /video_feed/wrist_l     → 손목캠 L MJPEG
GET /video_feed/wrist_r     → 손목캠 R MJPEG
```

## 4. WebSocket 메시지 (실시간)

### 서버 → 클라이언트

```json
// 로봇 상태
{ "type": "robot_status",
  "arm_state": { "L": "moving", "R": "idle" },
  "current_task": "pick_and_place_cup",
  "mode": "focus",
  "brain": "local",
  "e_stop": false }

// 관절 데이터 (디지털 트윈용)
{ "type": "joint_state",
  "arm": "L",
  "joints": [0.1, -0.3, 1.2, 0.0, 0.5, -0.2],
  "timestamp": "2026-04-13T09:00:00Z" }

// 인식 결과 스트림
{ "type": "perception_stream",
  "objects": [...],
  "posture": {...} }
```

### 클라이언트 → 서버

```json
// E-Stop
{ "type": "e_stop" }

// 태스크 취소
{ "type": "cancel_task" }
```

## 5. 디지털 트윈 구현 (R3F)

```
Week 3: R3F Canvas + 책상 평면 정적 렌더링
Week 3: urdf-loader로 SO-ARM101 URDF 마운트
Week 4: Zustand에서 joint_state WS 수신 → 3D 모델 실시간 반영
Week 6: 성능 최적화 (drei/Perf, FPS 60+ 목표)
```

```jsx
// 관절 바인딩 핵심
const joints = useRobotStore(state => state.joints.L)
useFrame(() => {
  jointRefs.forEach((ref, i) => {
    if (ref.current) ref.current.rotation.z = joints[i]
  })
})
```

## 6. 환경변수 설정 (.env)

```bash
BRAIN_PROVIDER=local          # local | galaxy | claude
BRAIN_HOST=192.168.10.2       # 2호기 IP (local 시)
# BRAIN_HOST=192.168.10.3     # 갤럭시북 IP (galaxy 시)
JETSON1_IP=192.168.10.1
JETSON2_IP=192.168.10.2
CAMERA_PORT=8080
API_PORT=8000
WS_PORT=8001
```
