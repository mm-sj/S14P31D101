// ──────────────────────────────────────────────
// SystemLog — 시스템 로그 터미널 (전체 폭)
//
// 🔰 AI 판단, 에러, 경고 등 로봇의 실시간 로그를
// 터미널 스타일로 표시합니다.
// ──────────────────────────────────────────────

import { memo, useEffect, useRef } from 'react';
import { Terminal, Trash2 } from 'lucide-react';
import { useActionStore } from '@/stores/useActionStore';
import type { LogEntry } from '@/stores/useActionStore';

const LEVEL_STYLES: Record<LogEntry['level'], { badge: string; text: string }> = {
  info: { badge: 'text-blue-400', text: 'text-zinc-300' },
  warn: { badge: 'text-amber-400', text: 'text-amber-200' },
  error: { badge: 'text-red-400', text: 'text-red-200' },
  ai: { badge: 'text-violet-400', text: 'text-violet-200' },
};

const LEVEL_LABELS: Record<LogEntry['level'], string> = {
  info: 'INFO',
  warn: 'WARN',
  error: 'ERR ',
  ai: ' AI ',
};

// 로그 엔트리는 한 번 만들어지면 변경되지 않으므로 메모이즈 — 새 로그 추가 시
// 기존 엔트리들은 리렌더 안 함. 작업 완료처럼 연속 로그가 올 때 메인 스레드 부담 감소.
const LogItem = memo(function LogItem({ log }: { log: LogEntry }) {
  const style = LEVEL_STYLES[log.level];
  const time = new Date(log.timestamp).toLocaleTimeString('ko-KR', {
    hour12: false,
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
  return (
    <div className="flex gap-2 py-0.5">
      <span className="text-zinc-600 shrink-0">{time}</span>
      <span className={`shrink-0 ${style.badge}`}>[{LEVEL_LABELS[log.level]}]</span>
      <span className={style.text}>{log.message}</span>
    </div>
  );
});

export function SystemLog() {
  const logs = useActionStore((s) => s.logs);
  const clearLogs = useActionStore((s) => s.clearLogs);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [logs]);

  return (
    <div className="flex-[3] min-h-0 bg-zinc-900 rounded-xl border border-zinc-800 flex flex-col overflow-hidden">
      {/* 헤더 */}
      <div className="flex items-center justify-between px-4 py-2 shrink-0">
        <h3 className="font-semibold text-sm flex items-center gap-2">
          <Terminal size={14} className="text-zinc-400" />
          System Log
          <span className="text-xs text-zinc-600 font-normal">{logs.length}</span>
        </h3>
        <button
          onClick={clearLogs}
          className="p-1 rounded hover:bg-zinc-800 text-zinc-500 hover:text-zinc-300 transition-colors cursor-pointer"
          title="로그 지우기"
        >
          <Trash2 size={12} />
        </button>
      </div>

      {/* 로그 영역 */}
      <div ref={scrollRef} className="flex-1 overflow-y-auto px-4 pb-2 font-mono text-xs leading-relaxed">
        {logs.length === 0 ? (
          <div className="h-full flex items-center justify-center text-zinc-500 text-xs">
            <p>로그 없음</p>
          </div>
        ) : (
          logs.map((log) => <LogItem key={log.id} log={log} />)
        )}
      </div>
    </div>
  );
}
