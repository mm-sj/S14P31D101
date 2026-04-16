// ──────────────────────────────────────────────
// 물체 관리 API — CRUD
// ──────────────────────────────────────────────

import { apiClient, unwrapResponse } from './client';
import type { RobotObject } from '@/types/robot';

/** 물체 생성용 타입 (id, createdAt 제외) */
export type CreateObjectPayload = Omit<RobotObject, 'id' | 'createdAt'>;

/** 물체 수정용 타입 (부분 업데이트 허용) */
export type UpdateObjectPayload = Partial<CreateObjectPayload>;

// ─── CRUD ────────────────────────────────────

/** 전체 물체 목록 조회 (GET /api/objects) */
export function getObjects(): Promise<RobotObject[]> {
  return unwrapResponse<RobotObject[]>(apiClient.get('/api/objects'));
}

/** 물체 추가 (POST /api/objects) */
export function createObject(payload: CreateObjectPayload): Promise<RobotObject> {
  return unwrapResponse<RobotObject>(apiClient.post('/api/objects', payload));
}

/** 물체 수정 (PUT /api/objects/{objectId}) */
export function updateObject(
  objectId: number,
  payload: UpdateObjectPayload,
): Promise<RobotObject> {
  return unwrapResponse<RobotObject>(
    apiClient.put(`/api/objects/${objectId}`, payload),
  );
}

/** 물체 삭제 (DELETE /api/objects/{objectId}) */
export function deleteObject(objectId: number): Promise<null> {
  return unwrapResponse<null>(apiClient.delete(`/api/objects/${objectId}`));
}
