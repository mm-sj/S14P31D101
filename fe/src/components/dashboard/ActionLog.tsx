// ──────────────────────────────────────────────
// ActionLog — 시스템 로그 터미널
//
// 🔰 쉬운 설명:
// 로봇의 머릿속에서 일어나는 일을 실시간으로 볼 수 있는
// 검은색 터미널 창입니다.
// ──────────────────────────────────────────────

import { useEffect, useRef } from 'react';
import { Trash2 } from 'lucide-react';
import { useActionStore } from '@/stores/useActionStore';
import type { LogEntry } from '@/stores/useActionStore';

/** 로그 레벨별 스타일 */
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

export function ActionLog() {
  const logs = useActionStore((s) => s.logs);
  const clearLogs = useActionStore((s) => s.clearLogs);
  const scrollRef = useRef<HTMLDivElement>(null);

  // 새 로그가 추가되면 자동 스크롤
  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [logs]);

  return (
    <div className="bg-zinc-900 rounded-xl border border-zinc-800 flex flex-col overflow-hidden">
      {/* 헤더 */}
      <div className="flex items-center justify-between px-3 py-2 border-b border-zinc-800">
        <div className="flex items-center gap-2">
          <span className="text-xs font-mono text-zinc-500">{'>'}_</span>
          <span className="text-xs font-semibold text-zinc-300">System Log</span>
          <span className="text-xs text-zinc-600">{logs.length}</span>
        </div>
        <button
          onClick={clearLogs}
          className="p-1 rounded hover:bg-zinc-800 text-zinc-500 hover:text-zinc-300 transition-colors cursor-pointer"
          title="로그 지우기"
        >
          <Trash2 size={12} />
        </button>
      </div>

      {/* 로그 영역 */}
      <div
        ref={scrollRef}
        className="flex-1 overflow-y-auto p-2 font-mono text-xs leading-relaxed min-h-[120px] max-h-[200px]"
      >
        {logs.length === 0 ? (
          <p className="text-zinc-600 text-center py-4">로그가 없습니다</p>
        ) : (
          logs.map((log) => {
            const style = LEVEL_STYLES[log.level];
            const time = new Date(log.timestamp).toLocaleTimeString('ko-KR', {
              hour12: false,
              hour: '2-digit',
              minute: '2-digit',
              second: '2-digit',
            });
            return (
              <div key={log.id} className="flex gap-2 py-0.5">
                <span className="text-zinc-600 shrink-0">{time}</span>
                <span className={`shrink-0 ${style.badge}`}>
                  [{LEVEL_LABELS[log.level]}]
                </span>
                <span className={style.text}>{log.message}</span>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}
