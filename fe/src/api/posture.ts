import { apiClient, unwrapResponse } from './client';
import type { PostureState } from '@/types/robot';

export interface CurrentPosture extends PostureState {
  timestamp: string;
  stale: boolean;
}

/** 현재 자세 조회 (GET /api/posture/current) */
export function getCurrentPosture(): Promise<CurrentPosture | null> {
  return unwrapResponse<CurrentPosture | null>(
    apiClient.get('/api/posture/current'),
  );
}
