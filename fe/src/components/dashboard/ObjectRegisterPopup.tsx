import { useState, useEffect } from 'react';
import { usePerceptionStore } from '@/stores/usePerceptionStore';
import { createObject } from '@/api/objects';
import { useActionStore } from '@/stores/useActionStore';

export function ObjectRegisterPopup() {
  const selected    = usePerceptionStore((s) => s.selectedDetection);
  const setSelected = usePerceptionStore((s) => s.setSelectedDetection);
  const addLog      = useActionStore((s) => s.addLog);

  const [name, setName]       = useState('');
  const [classId, setClassId] = useState(0);
  const [saving, setSaving]   = useState(false);

  // 박스 선택 시 이름 자동 채우기
  useEffect(() => {
    if (selected) {
      setName(selected.name ?? '');
      setClassId(0);
    }
  }, [selected]);

  if (!selected) return null;

  const pos = selected.position3d;

  async function handleSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!pos) return;
    setSaving(true);
    try {
      await createObject({
        name,
        classId,
        homeX: pos.x,
        homeY: pos.y,
        homeZ: pos.z ?? 0,
        displacementThreshold: 0.05,
        protected: false,
        fragile: false,
        temporary: false,
        heavy: false,
      });
      addLog({ level: 'info', message: `[물체 등록] '${name}' 등록 완료` });
      setSelected(null);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="absolute bottom-4 left-4 z-20 w-64 bg-zinc-900/95 border border-violet-500/40 rounded-xl shadow-2xl backdrop-blur-sm overflow-hidden">
      {/* 헤더 */}
      <div className="flex items-center justify-between px-4 py-2.5 border-b border-zinc-800 bg-violet-900/20">
        <div className="flex items-center gap-2">
          <span className="w-2 h-2 rounded-full bg-violet-400 animate-pulse" />
          <span className="text-xs font-semibold text-violet-300">물체 등록</span>
        </div>
        <button
          onClick={() => setSelected(null)}
          className="text-zinc-500 hover:text-zinc-300 text-lg leading-none transition-colors"
        >
          ×
        </button>
      </div>

      {/* 감지 정보 */}
      <div className="px-4 py-2 bg-zinc-800/40 border-b border-zinc-800 text-xs text-zinc-400 space-y-0.5">
        <div className="flex justify-between">
          <span>인식 이름</span>
          <span className="text-zinc-200 font-medium">{selected.name}</span>
        </div>
        {pos && (
          <div className="flex justify-between">
            <span>위치</span>
            <span className="text-zinc-300 tabular-nums">
              {(pos.x * 100).toFixed(1)}, {(pos.y * 100).toFixed(1)} cm
            </span>
          </div>
        )}
        <div className="flex justify-between">
          <span>신뢰도</span>
          <span className="text-emerald-400">{Math.round(selected.confidence * 100)}%</span>
        </div>
      </div>

      {/* 폼 */}
      <form onSubmit={handleSubmit} className="px-4 py-3 flex flex-col gap-3">
        <div>
          <label className="text-xs text-zinc-400 mb-1 block">라벨 (이름) <span className="text-red-400">*</span></label>
          <input
            required
            autoFocus
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="w-full bg-zinc-800 border border-zinc-700 rounded-lg px-3 py-1.5 text-sm text-zinc-100 placeholder-zinc-600 focus:outline-none focus:border-violet-500 focus:ring-1 focus:ring-violet-500/30 transition-colors"
            placeholder="예: pen, cup, remote"
          />
        </div>
        <div>
          <label className="text-xs text-zinc-400 mb-1 block">클래스 ID</label>
          <input
            type="number"
            min={0}
            value={classId}
            onChange={(e) => setClassId(Number(e.target.value))}
            className="w-full bg-zinc-800 border border-zinc-700 rounded-lg px-3 py-1.5 text-sm text-zinc-100 focus:outline-none focus:border-violet-500 focus:ring-1 focus:ring-violet-500/30 transition-colors"
          />
        </div>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => setSelected(null)}
            className="flex-1 py-1.5 bg-zinc-800 hover:bg-zinc-700 text-zinc-300 text-xs rounded-lg transition-colors"
          >
            취소
          </button>
          <button
            type="submit"
            disabled={saving || !pos}
            className="flex-1 py-1.5 bg-violet-700 hover:bg-violet-600 disabled:opacity-50 text-white text-xs font-medium rounded-lg transition-colors"
          >
            {saving ? '저장 중…' : '등록'}
          </button>
        </div>
      </form>
    </div>
  );
}
