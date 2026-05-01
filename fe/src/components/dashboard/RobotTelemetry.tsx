// ──────────────────────────────────────────────
// RobotTelemetry — 로봇 상태 모니터링 텔레메트리 UI
//
// 🔰 실시간으로 로봇의 관절 각도, 모드, 그립 상태를
// 시각적 게이지와 배지로 표시합니다.
// WebSocket → useRobotStore → 이 컴포넌트로 데이터가 흐릅니다.
// ──────────────────────────────────────────────

import { Activity, Grip } from 'lucide-react';
import { useRobotStore } from '@/stores/useRobotStore';
import { useSystemStore } from '@/stores/useSystemStore';
import type { RobotMode, ArmJointState } from '@/types/robot';

/** 관절 이름 (SO-ARM101 6축) */
const JOINT_NAMES = ['Base', 'Shoulder', 'Elbow', 'Wrist P', 'Wrist R', 'Wrist Y'];

/** 모드별 표시 설정 */
const MODE_CONFIG: Record<RobotMode, { label: string; color: string; bg: string }> = {
  idle: { label: '  ', color: 'text-zinc-400', bg: 'bg-zinc-700' },
  focus: { label: '집중', color: 'text-blue-400', bg: 'bg-blue-500/20' },
  movie: { label: '영화', color: 'text-purple-400', bg: 'bg-purple-500/20' },
  game: { label: '게임', color: 'text-emerald-400', bg: 'bg-emerald-500/20' },
  outing: { label: '퇴근', color: 'text-amber-400', bg: 'bg-amber-500/20' },
};

/** 관절 각도 바 색상 (각도 크기에 따라) */
function getAngleBarColor(deg: number): string {
  const abs = Math.abs(deg);
  if (abs < 45) return 'bg-emerald-500';
  if (abs < 90) return 'bg-amber-500';
  return 'bg-red-500';
}

/** 그리퍼 상태 표시 */
function GripperBadge({ value }: { value: number }) {
  const pct = Math.round(value * 100);
  const isOpen = value > 0.5;
  return (
    <div className={`flex items-center gap-1.5 px-2 py-1 rounded-md text-xs font-medium ${isOpen ? 'bg-emerald-500/15 text-emerald-400' : 'bg-zinc-700 text-zinc-400'
      }`}>
      <Grip size={12} />
      <span>{isOpen ? '열림' : '닫힘'}</span>
      <span className="text-zinc-500 font-mono">{pct}%</span>
    </div>
  );
}

/** 단일 팔의 관절 게이지 */
function ArmPanel({ arm, label }: { arm: ArmJointState; label: string }) {
  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between">
        <span className="text-xs font-semibold text-zinc-300">{label}</span>
        <GripperBadge value={arm.gripper} />
      </div>
      {arm.angles.map((deg, i) => {
        // -180 ~ +180 범위를 0~100%로 매핑
        const pct = Math.min(Math.abs(deg) / 180 * 100, 100);
        return (
          <div key={i} className="flex items-center gap-2">
            <span className="text-[10px] text-zinc-500 w-14 shrink-0 font-mono">{JOINT_NAMES[i]}</span>
            <div className="flex-1 h-1.5 bg-zinc-800 rounded-full overflow-hidden">
              <div
                className={`h-full rounded-full transition-all duration-150 ${getAngleBarColor(deg)}`}
                style={{ width: `${Math.max(pct, 2)}%` }}
              />
            </div>
            <span className="text-[10px] text-zinc-500 w-10 text-right font-mono shrink-0">
              {deg.toFixed(1)}°
            </span>
          </div>
        );
      })}
    </div>
  );
}

export function RobotTelemetry() {
  const mode = useRobotStore((s) => s.mode);
  const jointState = useRobotStore((s) => s.jointState);
  const eStopped = useRobotStore((s) => s.eStopped);
  const wsConnected = useSystemStore((s) => s.websocketConnected);


  const modeConf = MODE_CONFIG[mode];

  // 운영 상태 결정
  const operatingStatus = eStopped
    ? { label: 'E-STOP', color: 'text-red-400', bg: 'bg-red-500/20', dot: 'bg-red-400' }
    : wsConnected
      ? { label: '정상 작동', color: 'text-emerald-400', bg: 'bg-emerald-500/20', dot: 'bg-emerald-400' }
      : { label: '미연결', color: 'text-zinc-500', bg: 'bg-zinc-700', dot: 'bg-zinc-500' };

  return (
    <div className="flex-1 overflow-hidden bg-zinc-900 rounded-xl border border-zinc-800 flex flex-col">
      {/* 헤더 (항상 보임) */}
      <div className="flex items-center justify-between px-4 py-2.5 shrink-0">
        <div className="flex items-center gap-2">
          <Activity size={14} className="text-zinc-400" />
          <span className="text-sm font-semibold text-zinc-200">Telemetry</span>
        </div>
        <div className="flex items-center gap-2">
          {/* 운영 상태 배지 */}
          <div className={`flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[10px] font-medium ${operatingStatus.bg} ${operatingStatus.color}`}>
            <span className={`w-1.5 h-1.5 rounded-full ${operatingStatus.dot} ${eStopped ? 'animate-pulse' : ''}`} />
            {operatingStatus.label}
          </div>
          {/* 모드 배지 */}
          <div className={`px-2 py-0.5 rounded-full text-[10px] font-medium ${modeConf.bg} ${modeConf.color}`}>
            {modeConf.label}
          </div>
        </div>
      </div>

      {/* 관절 상세 (항상 보임) */}
      <div className="flex-1 overflow-hidden px-4 pb-2 space-y-2 min-h-0">
        {jointState?.left && jointState?.right ? (
          <>
            <ArmPanel arm={jointState.left} label="왼팔 (L)" />
            <div className="border-t border-zinc-800" />
            <ArmPanel arm={jointState.right} label="오른팔 (R)" />
          </>
        ) : (
          <div className="flex items-center justify-center h-full text-zinc-600 text-xs">
            관절 데이터 대기 중...
          </div>
        )}
      </div>
    </div>
  );
}
