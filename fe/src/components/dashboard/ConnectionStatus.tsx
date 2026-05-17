// ──────────────────────────────────────────────
// ConnectionStatus — WebSocket 연결 상태 인디케이터
//
// GNB 우측에 표시되는 작은 점 + 텍스트
// 🟢 Connected  🟡 Reconnecting  🔴 Disconnected
// ──────────────────────────────────────────────

import { useSystemStore } from '@/stores/useSystemStore';

export function ConnectionStatus() {
  const wsConnected = useSystemStore((s) => s.websocketConnected);
  const heartbeat = useSystemStore((s) => s.heartbeat);

  // 마지막 하트비트가 15초 이내면 건강, 아니면 불안정.
  // BE 가 5초 주기로 heartbeat 송신 (be/app/api/ws.py:_heartbeat_loop) — 3× 여유.
  const isHealthy = wsConnected && (heartbeat.lastReceivedAt === 0 || Date.now() - heartbeat.lastReceivedAt < 15_000);

  const status = wsConnected
    ? isHealthy
      ? 'connected'
      : 'unstable'
    : 'disconnected';

  const config = {
    connected: {
      dot: 'bg-emerald-400',
      pulse: 'bg-emerald-400/40',
      text: 'Connected',
      textColor: 'text-emerald-400',
    },
    unstable: {
      dot: 'bg-amber-400',
      pulse: 'bg-amber-400/40',
      text: 'Unstable',
      textColor: 'text-amber-400',
    },
    disconnected: {
      dot: 'bg-red-400',
      pulse: 'bg-red-400/40',
      text: 'Disconnected',
      textColor: 'text-red-400',
    },
  }[status];

  return (
    <div className="flex items-center gap-2 px-2 py-1 rounded-lg bg-zinc-800/50">
      <div className="relative flex items-center justify-center w-3 h-3">
        {/* 맥박 애니메이션 */}
        <span className={`absolute inset-0 rounded-full animate-ping ${config.pulse}`} />
        {/* 실제 점 */}
        <span className={`relative w-2 h-2 rounded-full ${config.dot}`} />
      </div>
      <span className={`text-xs font-medium ${config.textColor}`}>
        {config.text}
      </span>
    </div>
  );
}
