// ──────────────────────────────────────────────
// Jabis — 프론트엔드 타입 정의
// 백엔드 snake_case → 프론트엔드 camelCase 매핑 완료
// 물리 단위: 거리(m), 관절 각도(degree) — URDF 적용 시에만 rad 변환
// ──────────────────────────────────────────────

// ─── 공통 ────────────────────────────────────

/** 공통 REST API 응답 래퍼 */
export interface ApiResponse<T> {
  code: number;
  message: string;
  data: T | null;
}

// ─── 로봇 상태 ───────────────────────────────

/** 로봇 동작 모드 */
export type RobotMode = 'idle' | 'focus' | 'movie' | 'game' | 'outing';

/** 단일 팔의 관절 상태 */
export interface ArmJointState {
  /** 6축 관절 각도 배열 (단위: degree) — 백엔드 api_contract.md §3.1 */
  angles: number[];
  /** 그리퍼 개폐 값 (0 = 완전 닫힘, 1 = 완전 열림) */
  gripper: number;
}

/** 양팔 관절 상태 */
export interface JointState {
  left: ArmJointState;
  right: ArmJointState;
}

/** 로봇 전체 상태 (GET /api/robot/state) */
export interface RobotState {
  mode: RobotMode;
  jointState: JointState;
  taskQueue: TaskQueueItem[];
  /** 긴급 정지 여부 */
  eStopped: boolean;
}

/** 태스크 큐 아이템 (taskQueue 내부 요소) */
export interface TaskQueueItem {
  taskId: string;
  action: string;
  status: 'pending' | 'running' | 'done' | 'cancelled';
}

// ─── 비전 / 인식 ─────────────────────────────

/** YOLO 인식 물체 — perception.objects 배열 요소 (명세서 v7) */
export interface Detection {
  /** 등록된 물체 ID (예: "obj_001") */
  objectId: string;
  /** 물체 이름 */
  name: string;
  /** 인식 신뢰도 (0–1) */
  confidence: number;
  /** 3D 위치 (단위: m). depth 미연결 시 null */
  position3d: { x: number; y: number; z: number } | null;
  /** 홈 위치에서 벗어났는지 여부 */
  isDisplaced: boolean;
  /** Top View 2D 바운딩 박스 [x1, y1, x2, y2] — 카메라 원본 픽셀 좌표 */
  bbox?: [number, number, number, number];
  /** 물체 실제 높이 (단위: m) — cam_h - depth 로 임베디드에서 계산 */
  size3d?: { h: number };
}

/** 자세 메인 상태 (백엔드 PostureHistory.main_status 와 일치) */
export type PostureMainStatus =
  | 'normal'
  | 'warning'
  | 'turtle_neck'
  | 'posture_lean'
  | 'invalid'
  | 'yaw_invalid'
  | 'distance_invalid';

/** 자세 분석 결과 (posture) — 백엔드 api_contract.md §8.3 / posture.py */
export interface PostureState {
  /** 메인 상태 — `normal` 외엔 모두 경고 상태 */
  mainStatus: PostureMainStatus;
  /** 측정 모드 (예: 'sitting') */
  mainMode: string;
  /** 머리 pitch 각도 (degree). depth 미측정 시 null */
  pitchDeg: number | null;
  /** CVA(목경사각) 평균 (degree). 측정 실패 시 null */
  cvaMpMeanDeg: number | null;
  /** 좌우 기울기 (degree) */
  leanDeg: number | null;
  /** 캘리브레이션 대비 pitch 변화량 (degree) */
  deltaPitch: number | null;
  /** 캘리브레이션 대비 CVA 변화량 (degree) */
  deltaCva: number | null;
  /** 캘리브레이션 완료 여부 */
  calibrated: boolean;
}

/** 졸음 감지 결과 (drowsiness) */
export interface DrowsinessState {
  /** 졸음 감지 여부 */
  isDrowsy: boolean;
  /** EAR(Eye Aspect Ratio) 값 */
  earValue: number;
  /** 눈 감김 지속 시간 (단위: 초) */
  closedDuration: number;
}

// ─── 물체 관리 ───────────────────────────────

/** 등록된 물체 (GET /api/objects) */
export interface RobotObject {
  id: number;
  name: string;
  classId: number;
  /** 홈 좌표 X (단위: m) */
  homeX: number;
  /** 홈 좌표 Y (단위: m) */
  homeY: number;
  /** 홈 좌표 Z (단위: m) */
  homeZ: number;
  /** 변위 임계값 (단위: m) */
  displacementThreshold: number;
  protected: boolean;
  fragile: boolean;
  temporary: boolean;
  heavy: boolean;
  /** ISO 8601 */
  createdAt: string;
}

// ─── 자세 실시간 버퍼 ───────────────────────

/** 실시간 자세 추이 한 포인트 (usePerceptionStore.postureHistory 배열 요소) */
export interface PosturePoint {
  /** 수집 시각 (ms) */
  t: number;
  pitchDeg: number | null;
  status: PostureMainStatus;
}

// ─── 자세 히스토리 ──────────────────────────

/** 자세 히스토리 단건 레코드 (GET /api/history/posture) — interval_minutes 단위 집계 */
export interface PostureRecord {
  /** 시간대 "HH:MM" */
  time: string;
  /** good=정상 | warning=주의 | bad=거북목 */
  status: 'good' | 'warning' | 'bad';
  /** 해당 구간 평균 목 각도 */
  neckAngle: number | null;
}

/** 자세 일일 요약 (GET /api/history/posture/summary) */
export interface PostureSummaryData {
  /** 정상 자세 비율 (0–100) */
  goodPostureRatio: number;
  /** 거북목 감지 횟수 */
  turtleNeckCount: number;
  /** 가장 나쁜 시간대 문자열 */
  worstTimeRange: string;
}

/** 시간대별 집계 (FE에서 PostureRecord[] 를 시간별로 집계) */
export interface PostureHourlyStat {
  hour: number;
  good: number;
  warning: number;
  bad: number;
}

// ─── AI 판단 ─────────────────────────────────

/** AI 판단 응답 (Reason Response) */
export interface ReasonResponse {
  action: string;
  targetObject: string | null;
  arm: 'L' | 'R' | 'both';
  destination: 'home' | 'user' | 'trash' | null;
  ttsText: string;
  priority: number;
}

// ─── 시스템 / 연결 ───────────────────────────

/** 하트비트 정보 */
export interface HeartbeatInfo {
  /** 마지막 수신 타임스탬프 (ms) */
  lastReceivedAt: number;
  /** 서버 가동 시간 (단위: 초) */
  uptimeSec: number;
}

/** 시스템 연결 상태 (GET /api/robot/health) */
export interface SystemHealth {
  connected: boolean;
  uptimeSec: number;
}

// ─── 스토어 상태 타입 ────────────────────────

/** useRobotStore 상태 */
export interface RobotStoreState {
  mode: RobotMode;
  jointState: JointState;
  eStopped: boolean;

  setMode: (mode: RobotMode) => void;
  setJointState: (jointState: JointState) => void;
  setEStopped: (eStopped: boolean) => void;
  /** 부분 업데이트: 좌측 팔만 */
  setLeftArm: (arm: ArmJointState) => void;
  /** 부분 업데이트: 우측 팔만 */
  setRightArm: (arm: ArmJointState) => void;
}

/** usePerceptionStore 상태 */
export interface PerceptionStoreState {
  detections: Detection[];
  posture: PostureState;
  drowsiness: DrowsinessState;
  selectedDetection: Detection | null;
  postureHistory: PosturePoint[];
  focusSessionRunning: boolean;

  setDetections: (detections: Detection[]) => void;
  setPosture: (posture: PostureState) => void;
  setDrowsiness: (drowsiness: DrowsinessState) => void;
  setSelectedDetection: (detection: Detection | null) => void;
  appendPostureHistory: (point: PosturePoint) => void;
  clearPostureHistory: () => void;
  setFocusSessionRunning: (running: boolean) => void;
}

/** useSystemStore 상태 */
export interface SystemStoreState {
  websocketConnected: boolean;
  heartbeat: HeartbeatInfo;

  setWebsocketConnected: (connected: boolean) => void;
  setHeartbeat: (heartbeat: HeartbeatInfo) => void;
}
