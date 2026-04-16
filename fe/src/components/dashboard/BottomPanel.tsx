// ──────────────────────────────────────────────
// BottomPanel — 대시보드 하단 3칸 패널
//
// 🔰 Task Queue | Environment Objects | System Log
// 세 패널이 동일한 높이로 가로 배치됩니다.
// 모든 패널은 동일한 헤더 패턴(p-4 + 아이콘 + 타이틀)을 사용합니다.
// ──────────────────────────────────────────────

import { useEffect, useRef } from 'react';
import { ListTodo, Box, Terminal, Trash2 } from 'lucide-react';
import { usePerceptionStore } from '@/stores/usePerceptionStore';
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

/** 패널 공통 스타일 */
const PANEL_CLASS = 'bg-zinc-900 rounded-xl border border-zinc-800 p-4 flex flex-col overflow-hidden';
const HEADER_CLASS = 'font-semibold text-sm flex items-center gap-2 mb-3 shrink-0';
const ICON_SIZE = 14;
const EMPTY_CLASS = 'h-full flex items-center justify-center text-zinc-500 text-xs';

export function BottomPanel() {
  const detections = usePerceptionStore((s) => s.detections);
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
    <div className="flex-[3] flex gap-4 min-h-0">
      {/* ── 1. Task Queue ── */}
      <div className={`flex-1 ${PANEL_CLASS}`}>
        <h3 className={HEADER_CLASS}>
          <ListTodo size={ICON_SIZE} className="text-zinc-400" />
          Task Queue
        </h3>
        <div className="flex-1 overflow-y-auto">
          <div className={EMPTY_CLASS}>
            <p>대기 중인 태스크 없음</p>
          </div>
        </div>
      </div>

      {/* ── 2. Environment Objects ── */}
      <div className={`flex-1 ${PANEL_CLASS}`}>
        <h3 className={HEADER_CLASS}>
          <Box size={ICON_SIZE} className="text-zinc-400" />
          Environment Objects
        </h3>
        <div className="flex-1 overflow-y-auto pr-1">
          {detections.length === 0 ? (
            <div className={EMPTY_CLASS}>
              <p>감지된 물체 없음</p>
            </div>
          ) : (
            <ul className="space-y-2 relative">
              <div className="absolute left-2 top-2 bottom-2 w-px bg-zinc-800" />
              {detections.map((det, idx) => (
                <li key={idx} className="relative pl-6">
                  <span className="absolute left-[7px] top-1.5 w-1.5 h-1.5 rounded-full bg-emerald-500 ring-4 ring-zinc-900" />
                  <div className="bg-zinc-800/50 rounded-lg p-2.5 border border-zinc-800/50">
                    <div className="flex items-center justify-between">
                      <span className="text-sm font-medium text-zinc-200">{det.label}</span>
                      <span className="text-xs text-zinc-500">{Math.round(det.confidence * 100)}%</span>
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      {/* ── 3. System Log — 상단 우측 패널과 폭 통일 ── */}
      <div className={`w-[400px] shrink-0 ${PANEL_CLASS}`}>
        <div className="flex items-center justify-between mb-3 shrink-0">
          <h3 className="font-semibold text-sm flex items-center gap-2">
            <Terminal size={ICON_SIZE} className="text-zinc-400" />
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

        <div ref={scrollRef} className="flex-1 overflow-y-auto font-mono text-xs leading-relaxed">
          {logs.length === 0 ? (
            <div className={EMPTY_CLASS}>
              <p>로그 없음</p>
            </div>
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
    </div>
  );
}
