// ──────────────────────────────────────────────
// GNB (Global Navigation Bar) — 상단 글로벌 네비게이션
//
// 기존 사이드바(아이콘만) 대비 텍스트 포함 가로 탭 방식으로
// affordance(클릭 유도성)를 높인 네비게이션 바
// ──────────────────────────────────────────────

import { NavLink } from 'react-router-dom';
import { Monitor, BarChart3 } from 'lucide-react';
import { EStopButton } from './EStopButton';
import { ConnectionStatus } from '../dashboard/ConnectionStatus';
import { useRobotStore } from '@/stores/useRobotStore';
import { usePerceptionStore } from '@/stores/usePerceptionStore';
import { setRobotMode } from '@/api/robot';
import type { RobotMode } from '@/types/robot';

const MODE_ACCENT: Record<RobotMode, string> = {
  idle:   '#71717a',
  focus:  '#7c6cff',
  movie:  '#ff8a5a',
  game:   '#7fd9c2',
  outing: '#ffae42',
};

/** 네비게이션 탭 정의 */
const NAV_ITEMS = [
  { to: '/', label: '대시보드', icon: Monitor },
  { to: '/report', label: '리포트', icon: BarChart3 },
] as const;

/** 모드 정의 */
const MODE_OPTIONS: { value: RobotMode; label: string }[] = [
  { value: 'idle', label: '대기' },
  { value: 'focus', label: '집중' },
  { value: 'movie', label: '영화' },
  { value: 'game', label: '게임' },
  { value: 'outing', label: '외출' },
];

export function GNB() {
  const currentMode = useRobotStore((s) => s.mode);
  const accent = MODE_ACCENT[currentMode];
  const storeSetMode = useRobotStore((s) => s.setMode);

  const MONITORING_MODES = ['focus', 'movie', 'game'];

  const handleModeChange = async (e: React.ChangeEvent<HTMLSelectElement>) => {
    const newMode = e.target.value as RobotMode;
    const prevSessionRunning = usePerceptionStore.getState().focusSessionRunning;

    // 모니터링 모드에서 나갈 때 세션 정리
    if (MONITORING_MODES.includes(currentMode)) {
      usePerceptionStore.getState().setFocusSessionRunning(false);
    }

    storeSetMode(newMode); // 낙관적 업데이트
    try {
      await setRobotMode(newMode);
    } catch {
      storeSetMode(currentMode); // 모드 롤백
      // 세션 롤백: usePosturePolling effect 실행 후 덮어쓰도록 setTimeout 사용
      if (MONITORING_MODES.includes(currentMode)) {
        setTimeout(() => {
          usePerceptionStore.getState().setFocusSessionRunning(prevSessionRunning);
        }, 0);
      }
    }
  };

  return (
    <header
      className="relative z-10 w-full bg-zinc-900/90 px-4 shrink-0"
      style={{ borderBottom: `1px solid ${accent}`, transition: 'border-color 600ms ease' }}
    >
      <div className="flex items-center justify-between h-14">
        {/* ── 좌측: 로고 + 탭 ── */}
        <div className="flex items-center gap-6">
          {/* 로고 */}
          <img src="/jabis_logo.png" alt="Jabis" className="h-6 w-auto object-contain" />

          {/* 구분선 */}
          <div className="w-px h-6 bg-zinc-700" />

          {/* 네비게이션 탭 */}
          <nav className="flex items-center gap-1">
            {NAV_ITEMS.map(({ to, label, icon: Icon }) => (
              <NavLink
                key={to}
                to={to}
                end={to === '/'}
                className={({ isActive }) =>
                  `flex items-center gap-2 px-3 py-2 rounded-lg text-sm font-medium transition-colors ${isActive
                    ? 'bg-zinc-800 text-white'
                    : 'text-zinc-400 hover:text-zinc-200 hover:bg-zinc-800/50'
                  }`
                }
              >
                <Icon size={16} />
                <span>{label}</span>
              </NavLink>
            ))}
          </nav>
        </div>

        {/* ── 우측: 모드 + LLM 선택 + 연결 상태 + E-Stop ── */}
        <div className="flex items-center gap-3">
          <ConnectionStatus />
          {/* 모드 드롭다운 */}
          <div className="flex items-center gap-1.5">
            <span className="text-xs text-zinc-500 select-none">모드</span>
            <select
              value={currentMode}
              onChange={handleModeChange}
              className="bg-zinc-800 border border-zinc-700 rounded-lg px-3 py-1.5 text-xs outline-none text-zinc-300 cursor-pointer"
            >
              {MODE_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>
          <select className="bg-zinc-800 border border-zinc-700 rounded-lg px-3 py-1.5 text-xs outline-none text-zinc-300 cursor-pointer">
            <option>LLM: 7B (Local)</option>
            <option>LLM: 14B (GalaxyBook)</option>
          </select>
          <EStopButton />
        </div>
      </div>
    </header>
  );
}
