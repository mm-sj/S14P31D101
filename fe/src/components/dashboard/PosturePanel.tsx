import { usePerceptionStore } from '@/stores/usePerceptionStore';
import type { PostureMainStatus } from '@/types/robot';

const STATUS_CONFIG: Record<PostureMainStatus, { label: string; color: string; bg: string }> = {
  normal:           { label: '정상',    color: 'text-emerald-400', bg: 'bg-emerald-400/10 border-emerald-400/20' },
  warning:          { label: '주의',    color: 'text-amber-400',   bg: 'bg-amber-400/10 border-amber-400/20' },
  turtle_neck:      { label: '거북목',  color: 'text-red-400',     bg: 'bg-red-400/10 border-red-400/20' },
  posture_lean:     { label: '기울어짐', color: 'text-orange-400', bg: 'bg-orange-400/10 border-orange-400/20' },
  invalid:          { label: '측정 불가', color: 'text-gray-400',  bg: 'bg-gray-400/10 border-gray-400/20' },
  yaw_invalid:      { label: '측정 불가', color: 'text-gray-400',  bg: 'bg-gray-400/10 border-gray-400/20' },
  distance_invalid: { label: '측정 불가', color: 'text-gray-400',  bg: 'bg-gray-400/10 border-gray-400/20' },
};

function Metric({ label, value, unit, warn }: {
  label: string; value: number | null; unit?: string; warn?: boolean;
}) {
  return (
    <div className="flex items-center justify-between py-2 border-b border-zinc-800/60 last:border-0">
      <span className="text-xs text-zinc-500">{label}</span>
      <span className={`text-sm font-medium tabular-nums ${warn ? 'text-red-400' : 'text-zinc-200'}`}>
        {value !== null ? `${value.toFixed(1)}${unit ?? '°'}` : '—'}
      </span>
    </div>
  );
}

export function PosturePanel() {
  const posture = usePerceptionStore((s) => s.posture);
  const cfg     = STATUS_CONFIG[posture.mainStatus] ?? STATUS_CONFIG['invalid'];

  return (
    <div className="w-full h-full flex flex-col p-4 gap-3 min-h-0">
      <div className="flex items-center justify-between shrink-0">
        <span className="text-xs font-semibold text-zinc-300">자세 현황</span>
        <span className={`text-xs px-2.5 py-0.5 rounded-full border ${cfg.bg} ${cfg.color}`}>
          {cfg.label}
        </span>
      </div>

      <div className="flex-1 flex flex-col justify-center gap-0">
        <Metric
          label="고개 숙임 (Pitch)"
          value={posture.pitchDeg}
          warn={posture.mainStatus === 'turtle_neck'}
        />
        <Metric
          label="목 경사각 (CVA)"
          value={posture.cvaMpMeanDeg}
          warn={posture.cvaMpMeanDeg !== null && posture.cvaMpMeanDeg < 45}
        />
        <Metric
          label="좌우 기울기"
          value={posture.leanDeg}
          warn={posture.mainStatus === 'posture_lean'}
        />
        <Metric label="Pitch 변화량" value={posture.deltaPitch} />
        <div className="flex items-center justify-between pt-2">
          <span className="text-xs text-zinc-500">캘리브레이션</span>
          <span className={`text-xs ${posture.calibrated ? 'text-emerald-400' : 'text-zinc-600'}`}>
            {posture.calibrated ? '완료' : '미완료'}
          </span>
        </div>
      </div>
    </div>
  );
}
