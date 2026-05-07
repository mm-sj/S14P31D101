import { useState, useEffect, useRef } from 'react';
import { usePerceptionStore } from '@/stores/usePerceptionStore';

function fmtElapsed(ms: number) {
  const s   = Math.floor(ms / 1000);
  const h   = Math.floor(s / 3600);
  const m   = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  if (h > 0) return `${h}:${String(m).padStart(2, '0')}:${String(sec).padStart(2, '0')}`;
  return `${String(m).padStart(2, '0')}:${String(sec).padStart(2, '0')}`;
}

export function FocusTimer() {
  const isRunning          = usePerceptionStore((s) => s.focusSessionRunning);
  const setFocusRunning    = usePerceptionStore((s) => s.setFocusSessionRunning);
  const posture            = usePerceptionStore((s) => s.posture);

  // 경과 시간: 누적 ms + 현재 구간 실행 시간
  const accumulatedRef  = useRef(0);
  const segStartRef     = useRef<number | null>(null);
  const [elapsed, setElapsed] = useState(0);

  const [turtleCount, setTurtleCount]   = useState(0);
  const [warningCount, setWarningCount] = useState(0);
  const prevStatus = useRef(posture.mainStatus);

  // play → 구간 시작점 기록 / pause → 누적에 합산
  useEffect(() => {
    if (isRunning) {
      segStartRef.current = Date.now();
    } else {
      if (segStartRef.current !== null) {
        accumulatedRef.current += Date.now() - segStartRef.current;
        segStartRef.current = null;
      }
      setElapsed(accumulatedRef.current);
    }
  }, [isRunning]);

  // 1초 tick — 실행 중일 때만
  useEffect(() => {
    if (!isRunning) return;
    const id = setInterval(() => {
      if (segStartRef.current !== null) {
        setElapsed(accumulatedRef.current + Date.now() - segStartRef.current);
      }
    }, 1000);
    return () => clearInterval(id);
  }, [isRunning]);

  // 자세 상태 전환 카운팅 — 실행 중일 때만
  useEffect(() => {
    const prev = prevStatus.current;
    const curr = posture.mainStatus;
    if (prev !== curr) {
      prevStatus.current = curr;
      if (isRunning) {
        if (curr === 'turtle_neck') setTurtleCount((c) => c + 1);
        if (curr === 'warning')     setWarningCount((c) => c + 1);
      }
    }
  }, [posture.mainStatus, isRunning]);

  const hasStarted = elapsed > 0 || isRunning;

  return (
    <div className="w-full h-full flex flex-col p-4 gap-3 min-h-0 justify-between">
      <div className="flex items-center justify-between shrink-0">
        <span className="text-xs font-semibold text-zinc-300">집중 세션</span>
        {hasStarted && (
          <span className={`text-xs px-2 py-0.5 rounded-full ${
            isRunning
              ? 'bg-emerald-900/40 text-emerald-400 border border-emerald-400/20'
              : 'bg-zinc-800 text-zinc-500 border border-zinc-700'
          }`}>
            {isRunning ? '진행 중' : '일시정지'}
          </span>
        )}
      </div>

      {/* 타이머 + 버튼 */}
      <div className="flex-1 flex items-center justify-center gap-4">
        <button
          onClick={() => setFocusRunning(!isRunning)}
          title={isRunning ? '일시정지' : hasStarted ? '재개' : '시작'}
          className={`w-12 h-12 rounded-full shrink-0 flex items-center justify-center text-lg transition-colors ${
            isRunning
              ? 'bg-zinc-700 hover:bg-zinc-600 text-zinc-200'
              : 'bg-emerald-700 hover:bg-emerald-600 text-white'
          }`}
        >
          {isRunning ? '⏸' : '▶'}
        </button>
        <span className={`text-4xl font-bold tabular-nums tracking-tight transition-colors ${
          isRunning ? 'text-zinc-100' : 'text-zinc-600'
        }`}>
          {fmtElapsed(elapsed)}
        </span>
      </div>

      {/* 카운터 */}
      <div className="grid grid-cols-2 gap-2 shrink-0">
        <div className="bg-red-900/20 border border-red-400/20 rounded-lg px-3 py-2 text-center">
          <p className="text-xs text-zinc-500 mb-0.5">거북목 감지</p>
          <p className="text-xl font-bold text-red-400 tabular-nums">{turtleCount}회</p>
        </div>
        <div className="bg-amber-900/20 border border-amber-400/20 rounded-lg px-3 py-2 text-center">
          <p className="text-xs text-zinc-500 mb-0.5">자세 주의</p>
          <p className="text-xl font-bold text-amber-400 tabular-nums">{warningCount}회</p>
        </div>
      </div>
    </div>
  );
}
