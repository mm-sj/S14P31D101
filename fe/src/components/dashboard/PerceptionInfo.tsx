// ──────────────────────────────────────────────
// PerceptionInfo — 사용자 상태 요약 패널
//
// 🔰 카메라가 감지한 사용자의 자세와 졸음 상태를
// 한눈에 보여주는 위젯입니다.
//
// ⚠ 물체 인식 목록은 BottomPanel의 Environment Objects에서
// 전담하므로 여기서는 표시하지 않습니다 (중복 방지).
// ──────────────────────────────────────────────

import { Eye, Moon } from 'lucide-react';
import { usePerceptionStore } from '@/stores/usePerceptionStore';
import type { PostureMainStatus } from '@/types/robot';

const POSTURE_CONFIG: Record<
  PostureMainStatus,
  { label: string; color: string; bg: string }
> = {
  normal:       { label: '양호', color: 'text-emerald-400', bg: 'bg-emerald-400/10' },
  warning:      { label: '주의', color: 'text-amber-400',   bg: 'bg-amber-400/10' },
  turtle_neck:  { label: '거북목', color: 'text-red-400',   bg: 'bg-red-400/10' },
  posture_lean: { label: '기울어짐', color: 'text-amber-400', bg: 'bg-amber-400/10' },
  invalid:      { label: '측정 불가', color: 'text-gray-400', bg: 'bg-gray-400/10' },
  yaw_invalid:  { label: '측정 불가', color: 'text-gray-400', bg: 'bg-gray-400/10' },
  distance_invalid: { label: '측정 불가', color: 'text-gray-400', bg: 'bg-gray-400/10' },
};

export function PerceptionInfo() {
  const posture = usePerceptionStore((s) => s.posture);
  const drowsiness = usePerceptionStore((s) => s.drowsiness);

  const postureConfig = POSTURE_CONFIG[posture.mainStatus] ?? POSTURE_CONFIG.normal;
  const isAbnormal = posture.mainStatus !== 'normal';

  return (
    <div className="flex-1 overflow-hidden bg-zinc-900 rounded-xl border border-zinc-800 p-4 space-y-3">
      <h3 className="font-semibold text-sm flex items-center gap-2">
        <Eye size={14} className="text-zinc-400" />
        User Status
      </h3>

      {/* 자세 & 졸음 */}
      <div className="grid grid-cols-2 gap-2">
        {/* 자세 상태 */}
        <div className={`rounded-lg p-2 ${postureConfig.bg}`}>
          <p className="text-xs text-zinc-400 mb-0.5">자세</p>
          <p className={`text-sm font-semibold ${postureConfig.color}`}>
            {postureConfig.label}
          </p>
          {isAbnormal && posture.pitchDeg !== null && (
            <p className="text-xs text-zinc-400 mt-0.5 font-mono">
              pitch {posture.pitchDeg.toFixed(1)}°
            </p>
          )}
        </div>

        {/* 졸음 상태 */}
        <div className={`rounded-lg p-2 ${
          drowsiness.isDrowsy ? 'bg-red-400/10' : 'bg-zinc-800'
        }`}>
          <p className="text-xs text-zinc-400 mb-0.5 flex items-center gap-1">
            <Moon size={10} />
            졸음
          </p>
          <p className={`text-sm font-semibold ${
            drowsiness.isDrowsy ? 'text-red-400' : 'text-emerald-400'
          }`}>
            {drowsiness.isDrowsy ? '감지됨 ⚠️' : '정상'}
          </p>
          {drowsiness.isDrowsy && drowsiness.closedDuration > 0 && (
            <p className="text-xs text-red-300 mt-0.5">
              {drowsiness.closedDuration.toFixed(1)}초 감김
            </p>
          )}
        </div>
      </div>
    </div>
  );
}
