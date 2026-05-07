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
  const startRef      = useRef(Date.now());
  const [elapsed, setElapsed] = useState(0);
  const [turtleCount, setTurtleCount]   = useState(0);
  const [warningCount, setWarningCount] = useState(0);

  const posture    = usePerceptionStore((s) => s.posture);
  const prevStatus = useRef(posture.mainStatus);

  // 1초마다 경과 시간 갱신
  useEffect(() => {
    const id = setInterval(() => setElapsed(Date.now() - startRef.current), 1000);
    return () => clearInterval(id);
  }, []);

  // 상태 전환 시 카운트 증가 (동일 상태 반복 카운트 방지)
  useEffect(() => {
    const prev = prevStatus.current;
    const curr = posture.mainStatus;
    if (prev !== curr) {
      if (curr === 'turtle_neck')  setTurtleCount((c) => c + 1);
      if (curr === 'warning')      setWarningCount((c) => c + 1);
      prevStatus.current = curr;
    }
  }, [posture.mainStatus]);

  return (
    <div className="w-full h-full flex flex-col p-4 gap-3 min-h-0 justify-between">
      <span className="text-xs font-semibold text-zinc-300 shrink-0">집중 세션</span>

      {/* 타이머 */}
      <div className="flex-1 flex items-center justify-center">
        <span className="text-4xl font-bold tabular-nums tracking-tight text-zinc-100">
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
