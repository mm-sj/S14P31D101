import { PackageOpen } from 'lucide-react';
import { usePerceptionStore } from '@/stores/usePerceptionStore';

export function DisplacedObjectsCard() {
  const detections = usePerceptionStore((s) => s.detections);

  const displaced = detections.filter((d) => d.isDisplaced);
  const sorted = [...displaced, ...detections.filter((d) => !d.isDisplaced)];

  return (
    <div className="w-full h-full flex flex-col p-4 gap-3 min-h-0">
      <div className="flex items-center justify-between shrink-0">
        <span className="text-xs font-semibold text-zinc-300">물체 감지 현황</span>
        <div className="flex items-center gap-1.5">
          {displaced.length > 0 && (
            <span className="text-xs px-2 py-0.5 rounded-full bg-red-400/10 border border-red-400/20 text-red-400 animate-pulse">
              이탈 {displaced.length}
            </span>
          )}
          <span className="text-xs px-2 py-0.5 rounded-full bg-zinc-800 border border-zinc-700/40 text-zinc-500 tabular-nums">
            총 {detections.length}
          </span>
        </div>
      </div>

      {detections.length === 0 ? (
        <div className="flex-1 flex flex-col items-center justify-center gap-2 text-zinc-600">
          <PackageOpen size={22} />
          <span className="text-xs">감지된 물체 없음</span>
        </div>
      ) : (
        <div className="flex-1 overflow-y-auto space-y-1.5 min-h-0">
          {sorted.map((d) => (
            <div
              key={d.objectId}
              className={`flex items-center justify-between px-3 py-2 rounded-lg border ${
                d.isDisplaced
                  ? 'bg-red-400/5 border-red-400/20'
                  : 'bg-zinc-800/50 border-zinc-700/40'
              }`}
            >
              <div className="flex items-center gap-2">
                <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${
                  d.isDisplaced ? 'bg-red-400' : 'bg-emerald-400'
                }`} />
                <span className="text-xs text-zinc-300">{d.name}</span>
              </div>
              <div className="flex items-center gap-2">
                <span className="text-[10px] tabular-nums text-zinc-600">
                  {(d.confidence * 100).toFixed(0)}%
                </span>
                {d.isDisplaced && (
                  <span className="text-[10px] font-medium text-red-400">이탈</span>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
