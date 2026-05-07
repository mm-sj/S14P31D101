// ──────────────────────────────────────────────
// 히스토리 API — 로봇 활동 기록 조회
// ──────────────────────────────────────────────

import { apiClient, unwrapResponse } from './client';
import type { PostureRecord, PostureSummaryData } from '@/types/robot';

/** 히스토리 아이템 (추후 백엔드 확정 시 상세화) */
export interface HistoryItem {
  id: number;
  action: string;
  targetObject: string | null;
  timestamp: string;
  result: string;
}

/** 히스토리 요약 */
export interface HistorySummary {
  date: string;
  totalActions: number;
  summary: string;
}

/**
 * 히스토리 조회 (GET /api/history?date=YYYY-MM-DD)
 * @param date - ISO 날짜 문자열 (YYYY-MM-DD)
 */
export function getHistory(date: string): Promise<HistoryItem[]> {
  return unwrapResponse<HistoryItem[]>(
    apiClient.get('/api/history', { params: { date } }),
  );
}

/**
 * 히스토리 요약 조회 (GET /api/history/summary?date=YYYY-MM-DD)
 * @param date - ISO 날짜 문자열 (YYYY-MM-DD)
 */
export function getHistorySummary(date: string): Promise<HistorySummary> {
  return unwrapResponse<HistorySummary>(
    apiClient.get('/api/history/summary', { params: { date } }),
  );
}

/** 자세 히스토리 조회 (GET /api/history/posture?date=YYYY-MM-DD&interval_minutes=5) */
export function getPostureHistory(date: string, intervalMinutes = 5): Promise<PostureRecord[]> {
  return unwrapResponse<PostureRecord[]>(
    apiClient.get('/api/history/posture', { params: { date, interval_minutes: intervalMinutes } }),
  );
}

/** 자세 일일 요약 (GET /api/history/posture/summary?date=YYYY-MM-DD) */
export function getPostureSummary(date: string): Promise<PostureSummaryData> {
  return unwrapResponse<PostureSummaryData>(
    apiClient.get('/api/history/posture/summary', { params: { date } }),
  );
}
