import { usePerceptionStore } from '@/stores/usePerceptionStore';

const EAR_THRESHOLD = 0.25;
const EAR_MAX = 0.40;

export function DrowsinessCard() {
  const drowsiness = usePerceptionStore((s) => s.drowsiness);
  const { isDrowsy, earValue, closedDuration } = drowsiness;

  const earPct = Math.max(0, Math.min((earValue / EAR_MAX) * 100, 100));
  const isCritical = closedDuration >= 2;

  return (
    <div className="w-full h-full flex flex-col p-4 gap-3 min-h-0">
      <div className="flex items-center justify-between shrink-0">
        <span className="text-xs font-semibold text-zinc-300">졸음 감지</span>
        <span className={`text-xs px-2.5 py-0.5 rounded-full border ${
          isDrowsy
            ? 'bg-red-400/10 border-red-400/20 text-red-400 animate-pulse'
            : 'bg-emerald-400/10 border-emerald-400/20 text-emerald-400'
        }`}>
          {isDrowsy ? '졸음 감지됨' : '정상'}
        </span>
      </div>

      <div className="flex-1 flex flex-col justify-center gap-4">
        {/* EAR 게이지 */}
        <div>
          <div className="flex justify-between text-xs mb-1.5">
            <span className="text-zinc-500">눈 개방도 (EAR)</span>
            <span className="tabular-nums text-zinc-300">{earValue.toFixed(3)}</span>
          </div>
          <div className="h-2 bg-zinc-800 rounded-full overflow-hidden relative">
            {/* 임계값 마커 */}
            <div
              className="absolute top-0 bottom-0 w-px bg-red-500/60 z-10"
              style={{ left: `${(EAR_THRESHOLD / EAR_MAX) * 100}%` }}
            />
            <div
              className={`h-full rounded-full transition-all duration-300 ${
                isDrowsy ? 'bg-red-500' : 'bg-emerald-500'
              }`}
              style={{ width: `${earPct}%` }}
            />
          </div>
          <div className="flex justify-between text-[10px] text-zinc-700 mt-1">
            <span>0</span>
            <span className="text-red-700">임계 {EAR_THRESHOLD}</span>
            <span>{EAR_MAX}</span>
          </div>
        </div>

        {/* 눈 감김 지속 시간 */}
        <div className="flex items-center justify-between py-2.5 px-3 rounded-lg bg-zinc-800/50 border border-zinc-700/40">
          <span className="text-xs text-zinc-500">눈 감김 지속</span>
          <span className={`text-lg font-bold tabular-nums ${
            isCritical ? 'text-red-400' : 'text-zinc-300'
          }`}>
            {closedDuration.toFixed(1)}
            <span className="text-xs font-normal text-zinc-500 ml-0.5">초</span>
          </span>
        </div>
      </div>
    </div>
  );
}
