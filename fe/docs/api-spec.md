# DeskMate API & Type Specification (FE Context)

이 문서는 DeskMate 프론트엔드 개발을 위한 AI 컨텍스트 문서입니다. 프론트엔드 코드를 생성할 때 아래 규칙과 API 명세를 반드시 엄수하세요.

## 🚨 [AI 필수 준수 규칙]
1. **Naming Convention**: 백엔드 API 응답은 `snake_case`이지만, 프론트엔드 내부 TypeScript 인터페이스 및 변수명은 반드시 `camelCase`로 변환하여 사용합니다. (Axios Interceptor 또는 컴포넌트 레벨에서 매핑)
2. **Physical Units**: 
   - 거리/좌표: 미터(m) 단위 유지 (`homeX`, `homeY`, `homeZ`)
   - 각도: 내부 로직은 라디안(rad), UI 화면 표시 시에만 degree로 변환.
3. **Common Response**: 모든 REST API는 `{ code: number, message: string, data: T | null }` 형태를 띱니다.

---

## 📦 1. Core TypeScript Interfaces

```typescript
// 공통 API 응답 래퍼
export interface ApiResponse<T> {
  code: number;
  message: string;
  data: T | null;
}

// 1. 물체 (Object)
export interface RobotObject {
  id: number;
  name: string;
  classId: number;
  homeX: number;
  homeY: number;
  homeZ: number;
  displacementThreshold: number;
  protected: boolean;
  fragile: boolean;
  temporary: boolean;
  heavy: boolean;
  createdAt: string; // ISO 8601
}

// 2. 로봇 상태 (Robot State)
export interface RobotState {
  mode: 'idle' | 'focus' | 'movie' | 'game' | 'outing';
  jointState: {
    left: { angles: number[]; gripper: number };
    right: { angles: number[]; gripper: number };
  };
  taskQueue: any[];
  eStopped: boolean;
}

// 3. AI 판단 응답 (Reason Response)
export interface ReasonResponse {
  action: string;
  targetObject: string | null;
  arm: 'L' | 'R' | 'both';
  destination: 'home' | 'user' | 'trash' | null;
  ttsText: string;
  priority: number;
}
🌐 2. REST API Endpoints
🛑 긴급 정지 (E-Stop)
정지: POST /api/e-stop -> eStopped: true 상태 트리거

복귀: POST /api/e-stop/resume -> eStopped: false 상태 트리거

🤖 모드 & 제어 (Mode & Command)
모드 조회: GET /api/robot/mode

모드 전환: POST /api/robot/mode (body: { mode: 'focus' | 'movie' | 'game' | 'outing' })

수동 명령: POST /api/robot/command (body: action, target, arm 등)

액션 승인/취소: POST /api/robot/action-confirm (body: { taskId, decision: 'confirm' | 'cancel' })

📦 물체 관리 (Objects CRUD)
조회: GET /api/objects -> ApiResponse<RobotObject[]>

추가: POST /api/objects (body: RobotObject Omit id/createdAt)

수정: PUT /api/objects/{objectId}

삭제: DELETE /api/objects/{objectId}

📊 데이터 & 상태 (Data & State)
연결 상태: GET /api/robot/health -> { connected: boolean, uptimeSec: number }

스냅샷: GET /api/robot/state -> ApiResponse<RobotState>

히스토리 조회: GET /api/history?date=YYYY-MM-DD

히스토리 요약: GET /api/history/summary?date=YYYY-MM-DD