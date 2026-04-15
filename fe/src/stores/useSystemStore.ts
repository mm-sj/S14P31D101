// ──────────────────────────────────────────────
// useSystemStore — 통신 및 시스템 상태 (저빈도)
// WebSocket 연결, 하트비트, 긴급 정지 상태 관리
// ──────────────────────────────────────────────

import { create } from 'zustand';
import type { SystemStoreState, HeartbeatInfo } from '@/types/robot';

const INITIAL_HEARTBEAT: HeartbeatInfo = {
  lastReceivedAt: 0,
  uptimeSec: 0,
};

export const useSystemStore = create<SystemStoreState>()((set) => ({
  websocketConnected: false,
  heartbeat: INITIAL_HEARTBEAT,
  eStopped: false,

  setWebsocketConnected: (connected: boolean) =>
    set({ websocketConnected: connected }),

  setHeartbeat: (heartbeat: HeartbeatInfo) => set({ heartbeat }),

  setEStopped: (eStopped: boolean) => set({ eStopped }),
}));
