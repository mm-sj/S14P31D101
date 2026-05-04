// ──────────────────────────────────────────────
// useActionStore — 액션 승인 및 시스템 로그 관리
//
// 🔰 쉬운 설명:
// 로봇이 "이거 해도 돼?" 하고 물어보는 대기 액션과,
// 시스템에서 일어나는 일을 기록하는 로그 저장소입니다.
// ──────────────────────────────────────────────

import { create } from 'zustand';

/** 대기 중인 액션 (로봇이 승인을 기다리는 작업) */
export interface PendingAction {
  taskId: string;
  action: string;
  targetObject: string | null;
  arm: 'L' | 'R' | 'both';
  ttsText: string;
  priority: number;
  /** 요청 시각 (ms) */
  requestedAt: number;
}

/** 시스템 로그 한 줄 */
export interface LogEntry {
  id: string;
  timestamp: number;
  level: 'info' | 'warn' | 'error' | 'ai';
  message: string;
}

interface ActionStoreState {
  /** 승인 대기 중인 액션 목록 */
  pendingActions: PendingAction[];
  /** 시스템 로그 (최대 200개 유지) */
  logs: LogEntry[];

  addPendingAction: (action: PendingAction) => void;
  removePendingAction: (taskId: string) => void;
  addLog: (entry: Omit<LogEntry, 'id' | 'timestamp'>) => void;
  clearLogs: () => void;
  clearPendingActions: () => void;
}

/** 로그 최대 보관 개수 */
const MAX_LOGS = 200;

let logCounter = 0;

export const useActionStore = create<ActionStoreState>()((set) => ({
  pendingActions: [],
  logs: [],

  addPendingAction: (action) =>
    set((s) => ({
      pendingActions: [...s.pendingActions, action],
    })),

  removePendingAction: (taskId) =>
    set((s) => ({
      pendingActions: s.pendingActions.filter((a) => a.taskId !== taskId),
    })),

  addLog: (entry) =>
    set((s) => {
      const newLog: LogEntry = {
        ...entry,
        id: `log-${++logCounter}`,
        timestamp: Date.now(),
      };
      const logs = [...s.logs, newLog];
      // 오래된 로그 자동 삭제
      return { logs: logs.length > MAX_LOGS ? logs.slice(-MAX_LOGS) : logs };
    }),

  clearLogs: () => set({ logs: [] }),
  clearPendingActions: () => set({ pendingActions: [] }),
}));
