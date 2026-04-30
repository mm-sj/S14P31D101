import { useEffect, useRef, useState } from 'react';
import { Outlet } from 'react-router-dom';
import { GNB } from './GNB';
import { useMinViewport } from '@/hooks/useMinViewport';
import { useRobotStore } from '@/stores/useRobotStore';
import type { RobotMode } from '@/types/robot';

const MODE_ACCENT: Record<RobotMode, string> = {
  idle:   '#71717a',
  focus:  '#7c6cff',
  movie:  '#ff8a5a',
  game:   '#7fd9c2',
  outing: '#ffae42',
};

export function Layout() {
  const isViewportValid = useMinViewport();
  const mode = useRobotStore((s) => s.mode);
  const accent = MODE_ACCENT[mode];

  const prevModeRef = useRef(mode);
  const [flash, setFlash] = useState(false);

  useEffect(() => {
    if (prevModeRef.current === mode) return;
    prevModeRef.current = mode;
    setFlash(true);
    const t = setTimeout(() => setFlash(false), 800);
    return () => clearTimeout(t);
  }, [mode]);

  if (!isViewportValid) {
    return (
      <div className="flex items-center justify-center h-screen bg-zinc-950 text-zinc-50 p-8">
        <div className="text-center space-y-3">
          <span className="material-symbols-outlined opacity-80 mb-4" style={{ fontSize: '64px' }}>computer</span>
          <h2 className="text-lg font-bold">최소 1280×720 해상도 필요</h2>
          <p className="text-sm text-zinc-400">
            Jabis는 최소 1280×720 해상도의<br />
            데스크톱 모니터에 최적화되어 있습니다.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="relative flex flex-col w-full h-screen overflow-hidden text-zinc-50 bg-zinc-950">
      {/* 모드별 배경 tint — 모드 변경 시 순간 플래시 후 잔류 */}
      <div
        className="absolute inset-0 pointer-events-none z-0"
        style={{
          backgroundColor: accent,
          opacity: flash ? 0.22 : 0.12,
          transition: 'background-color 600ms ease, opacity 800ms ease',
        }}
      />
      <GNB />
      <main className="relative z-10 flex-1 overflow-hidden p-4">
        <Outlet />
      </main>
    </div>
  );
}
