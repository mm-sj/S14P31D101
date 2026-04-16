// ──────────────────────────────────────────────
// 로봇 API — 모드, 제어, 상태, E-Stop
// ──────────────────────────────────────────────

import { apiClient, unwrapResponse } from './client';
import type { RobotState, RobotMode, ReasonResponse, ApiResponse } from '@/types/robot';

// ─── 로봇 상태 ───────────────────────────────

/** 로봇 전체 상태 스냅샷 조회 (GET /api/robot/state) */
export function getRobotState(): Promise<RobotState> {
  return unwrapResponse<RobotState>(apiClient.get('/api/robot/state'));
}

/** 로봇 현재 모드 조회 (GET /api/robot/mode) */
export function getRobotMode(): Promise<{ mode: RobotMode }> {
  return unwrapResponse<{ mode: RobotMode }>(apiClient.get('/api/robot/mode'));
}

// ─── 모드 전환 ───────────────────────────────

/** 로봇 모드 변경 (POST /api/robot/mode) */
export function setRobotMode(mode: RobotMode): Promise<{ mode: RobotMode }> {
  return unwrapResponse<{ mode: RobotMode }>(
    apiClient.post('/api/robot/mode', { mode }),
  );
}

// ─── E-Stop ──────────────────────────────────
// ⚠ 백엔드 E-Stop 엔드포인트는 표준 ApiResponse 래퍼 없이
// { status, e_stop } 형태로 직접 응답하므로 unwrapResponse를 사용하지 않음

/** 긴급 정지 (POST /api/e-stop) → { status: "stopped", eStop: true } */
export async function triggerEStop(): Promise<{ status: string; eStop: boolean }> {
  const { data } = await apiClient.post('/api/e-stop');
  return data;
}

/** 긴급 정지 복귀 (POST /api/e-stop/resume) → { status: "resumed", eStop: false } */
export async function resumeEStop(): Promise<{ status: string; eStop: boolean }> {
  const { data } = await apiClient.post('/api/e-stop/resume');
  return data;
}

// ─── 수동 명령 ───────────────────────────────

export interface RobotCommandPayload {
  action: string;
  target?: string;
  arm?: 'L' | 'R' | 'both';
}

/** 수동 명령 전송 (POST /api/robot/command) */
export function sendRobotCommand(
  payload: RobotCommandPayload,
): Promise<ReasonResponse> {
  return unwrapResponse<ReasonResponse>(
    apiClient.post('/api/robot/command', payload),
  );
}

// ─── 액션 승인/취소 ──────────────────────────

export interface ActionConfirmPayload {
  taskId: string;
  decision: 'confirm' | 'cancel';
}

/** 액션 승인/취소 (POST /api/robot/action-confirm) */
export function confirmAction(
  payload: ActionConfirmPayload,
): Promise<ApiResponse<null>> {
  return unwrapResponse<ApiResponse<null>>(
    apiClient.post('/api/robot/action-confirm', payload),
  );
}

// ─── 헬스 체크 ───────────────────────────────

/** 연결 상태 확인 (GET /api/robot/health) */
export function getRobotHealth(): Promise<{
  connected: boolean;
  uptimeSec: number;
}> {
  return unwrapResponse<{ connected: boolean; uptimeSec: number }>(
    apiClient.get('/api/robot/health'),
  );
}
