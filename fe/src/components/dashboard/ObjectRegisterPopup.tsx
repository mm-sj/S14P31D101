import { useState, useEffect } from 'react';
import { X } from 'lucide-react';
import { usePerceptionStore } from '@/stores/usePerceptionStore';
import { createObject } from '@/api/objects';

export function ObjectRegisterPopup() {
  const selected = usePerceptionStore((s) => s.selectedDetection);
  const setSelected = usePerceptionStore((s) => s.setSelectedDetection);

  const [name, setName] = useState('');
  const [fragile, setFragile] = useState(false);
  const [isProtected, setIsProtected] = useState(false);
  const [heavy, setHeavy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (selected) {
      setName(selected.name);
      setFragile(false);
      setIsProtected(false);
      setHeavy(false);
      setError(null);
    }
  }, [selected]);

  if (!selected) return null;

  const pos = selected.position3d;

  const handleSubmit = async () => {
    setLoading(true);
    setError(null);
    try {
      await createObject({
        name,
        classId: 0,
        homeX: pos?.x ?? 0,
        homeY: pos?.y ?? 0,
        homeZ: pos?.z ?? 0,
        displacementThreshold: 0.05,
        protected: isProtected,
        fragile,
        temporary: false,
        heavy,
      });
      setSelected(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : '등록 실패');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="absolute top-4 right-4 z-20 w-56 bg-zinc-900 border border-zinc-700 rounded-xl shadow-2xl p-4 flex flex-col gap-3">
      <div className="flex items-center justify-between">
        <span className="text-xs font-semibold text-zinc-300">물체 등록</span>
        <button onClick={() => setSelected(null)} className="text-zinc-500 hover:text-zinc-300 transition-colors">
          <X size={14} />
        </button>
      </div>

      {/* 이름 */}
      <div className="flex flex-col gap-1">
        <label className="text-[10px] text-zinc-500">이름</label>
        <input
          value={name}
          onChange={(e) => setName(e.target.value)}
          className="bg-zinc-800 border border-zinc-700 rounded-lg px-2.5 py-1.5 text-xs text-zinc-200 outline-none focus:border-zinc-500"
        />
      </div>

      {/* 위치 */}
      {pos && (
        <div className="text-[10px] text-zinc-600 font-mono">
          x {pos.x.toFixed(3)} / y {pos.y.toFixed(3)} / z {pos.z.toFixed(3)}
        </div>
      )}

      {/* 속성 */}
      <div className="flex flex-col gap-1.5">
        {([
          ['fragile', '깨지기 쉬움', fragile, setFragile],
          ['protected', '이동 금지', isProtected, setIsProtected],
          ['heavy', '무거움', heavy, setHeavy],
        ] as const).map(([key, label, val, setter]) => (
          <label key={key} className="flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              checked={val as boolean}
              onChange={(e) => (setter as (v: boolean) => void)(e.target.checked)}
              className="accent-violet-500"
            />
            <span className="text-xs text-zinc-400">{label}</span>
          </label>
        ))}
      </div>

      {error && <p className="text-[10px] text-red-400">{error}</p>}

      <button
        onClick={handleSubmit}
        disabled={loading || !name.trim()}
        className="w-full py-1.5 rounded-lg bg-violet-700 hover:bg-violet-600 disabled:bg-zinc-700 disabled:text-zinc-500 text-white text-xs font-semibold transition-colors"
      >
        {loading ? '등록 중…' : '등록'}
      </button>
    </div>
  );
}
