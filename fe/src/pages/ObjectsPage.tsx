import { useState, useEffect, useCallback } from 'react';
import type { RobotObject } from '@/types/robot';
import { getObjects, createObject, updateObject, deleteObject } from '@/api/objects';
import type { CreateObjectPayload } from '@/api/objects';

// ── 유틸 ──
function fmtCoord(v: number) {
  return `${(v * 100).toFixed(1)}`;
}
function fmtDate(iso: string) {
  return new Date(iso).toLocaleDateString('ko-KR', { month: 'short', day: 'numeric' });
}
function objToForm(obj: RobotObject): CreateObjectPayload {
  return {
    name: obj.name,
    classId: obj.classId,
    homeX: obj.homeX,
    homeY: obj.homeY,
    homeZ: obj.homeZ,
    displacementThreshold: obj.displacementThreshold,
    protected: obj.protected,
    fragile: obj.fragile,
    temporary: obj.temporary,
    heavy: obj.heavy,
  };
}

// ── 상수 ──
const EMPTY_FORM: CreateObjectPayload = {
  name: '',
  classId: 0,
  homeX: 0,
  homeY: 0,
  homeZ: 0,
  displacementThreshold: 0.05,
  protected: false,
  fragile: false,
  temporary: false,
  heavy: false,
};

const ATTR_LIST: {
  key: 'protected' | 'fragile' | 'temporary' | 'heavy';
  label: string;
  badge: string;
}[] = [
  { key: 'protected', label: '보호',     badge: 'bg-zinc-700 text-zinc-300' },
  { key: 'fragile',   label: '충격주의', badge: 'bg-amber-900/70 text-amber-300' },
  { key: 'temporary', label: '임시',     badge: 'bg-sky-900/70 text-sky-300' },
  { key: 'heavy',     label: '무거움',   badge: 'bg-rose-900/70 text-rose-300' },
];

// ── 폼 입력 컴포넌트 ──
function Field({ label, required, children }: { label: string; required?: boolean; children: React.ReactNode }) {
  return (
    <div>
      <label className="text-xs text-zinc-400 mb-1 block">
        {label} {required && <span className="text-red-400">*</span>}
      </label>
      {children}
    </div>
  );
}

const inputCls =
  'w-full bg-zinc-800 border border-zinc-700 rounded-lg px-3 py-2 text-sm text-zinc-100 placeholder-zinc-600 focus:outline-none focus:border-cyan-600 focus:ring-1 focus:ring-cyan-600/30 transition-colors';

// ── 메인 페이지 ──
export default function ObjectsPage() {
  const [objects, setObjects]   = useState<RobotObject[]>([]);
  const [loading, setLoading]   = useState(true);
  const [modalOpen, setModal]   = useState(false);
  const [editTarget, setEdit]   = useState<RobotObject | null>(null);
  const [deleteId, setDeleteId] = useState<number | null>(null);
  const [saving, setSaving]     = useState(false);
  const [form, setForm]         = useState<CreateObjectPayload>(EMPTY_FORM);

  // ── 목록 로드 ──
  const loadObjects = useCallback(async () => {
    setLoading(true);
    try {
      setObjects(await getObjects());
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { loadObjects(); }, [loadObjects]);

  // ── 모달 열기/닫기 ──
  function openAdd() {
    setEdit(null);
    setForm(EMPTY_FORM);
    setModal(true);
  }
  function openEdit(obj: RobotObject) {
    setEdit(obj);
    setForm(objToForm(obj));
    setModal(true);
  }
  function closeModal() { setModal(false); }

  // ── 폼 필드 업데이트 ──
  function setField<K extends keyof CreateObjectPayload>(key: K, value: CreateObjectPayload[K]) {
    setForm((prev) => ({ ...prev, [key]: value }));
  }

  // ── 저장 ──
  async function handleSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setSaving(true);
    try {
      if (editTarget) {
        const updated = await updateObject(editTarget.id, form);
        setObjects((prev) => prev.map((o) => (o.id === updated.id ? updated : o)));
      } else {
        const created = await createObject(form);
        setObjects((prev) => [...prev, created]);
      }
      closeModal();
    } finally {
      setSaving(false);
    }
  }

  // ── 삭제 ──
  async function handleDelete(id: number) {
    try {
      await deleteObject(id);
      setObjects((prev) => prev.filter((o) => o.id !== id));
    } finally {
      setDeleteId(null);
    }
  }

  return (
    <div className="w-full h-full flex flex-col gap-4 overflow-hidden">

      {/* ── 헤더 ── */}
      <header className="flex justify-between items-center bg-zinc-900 px-5 py-4 rounded-xl border border-zinc-800 shrink-0">
        <div>
          <h1 className="text-xl font-bold">물체 관리</h1>
          <p className="text-sm text-zinc-400 mt-0.5">
            {loading ? '로딩 중…' : `${objects.length}개 등록됨`}
            &ensp;—&ensp;홈 위치 및 속성 설정
          </p>
        </div>
        <button
          onClick={openAdd}
          className="flex items-center gap-1.5 px-4 py-2 bg-cyan-700 hover:bg-cyan-600 text-white text-sm font-medium rounded-lg transition-colors"
        >
          <span className="text-lg leading-none">＋</span>
          물체 추가
        </button>
      </header>

      {/* ── 테이블 ── */}
      <div className="flex-1 bg-zinc-900 rounded-xl border border-zinc-800 overflow-hidden flex flex-col min-h-0">
        {loading ? (
          <div className="flex-1 flex items-center justify-center text-zinc-500 text-sm">
            로딩 중…
          </div>
        ) : objects.length === 0 ? (
          <div className="flex-1 flex flex-col items-center justify-center gap-3 text-zinc-500">
            <span className="text-5xl select-none">📦</span>
            <span className="text-sm">등록된 물체가 없습니다</span>
            <button
              onClick={openAdd}
              className="text-xs text-cyan-400 hover:text-cyan-300 underline transition-colors"
            >
              첫 번째 물체 추가하기
            </button>
          </div>
        ) : (
          <div className="overflow-auto flex-1">
            <table className="w-full text-sm border-collapse">
              <thead className="sticky top-0 z-10 bg-zinc-800/90 backdrop-blur-sm">
                <tr>
                  {['이름', '클래스', '홈 위치 (cm)', '변위 임계값', '속성', '등록일', ''].map((h) => (
                    <th
                      key={h}
                      className="text-left text-xs text-zinc-400 font-medium uppercase tracking-wider px-4 py-3 whitespace-nowrap"
                    >
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {objects.map((obj) => (
                  <tr
                    key={obj.id}
                    className="border-t border-zinc-800/70 hover:bg-zinc-800/30 transition-colors"
                  >
                    {/* 이름 */}
                    <td className="px-4 py-3 font-medium text-zinc-100">{obj.name}</td>

                    {/* 클래스 ID */}
                    <td className="px-4 py-3 text-zinc-400 tabular-nums">{obj.classId}</td>

                    {/* 홈 위치 */}
                    <td className="px-4 py-3 text-zinc-400 tabular-nums whitespace-nowrap text-xs">
                      <span className="text-zinc-600">X</span>&nbsp;{fmtCoord(obj.homeX)}
                      &ensp;
                      <span className="text-zinc-600">Y</span>&nbsp;{fmtCoord(obj.homeY)}
                      &ensp;
                      <span className="text-zinc-600">Z</span>&nbsp;{fmtCoord(obj.homeZ)}
                    </td>

                    {/* 변위 임계값 */}
                    <td className="px-4 py-3 text-zinc-400 tabular-nums text-xs">
                      {fmtCoord(obj.displacementThreshold)} cm
                    </td>

                    {/* 속성 배지 */}
                    <td className="px-4 py-3">
                      <div className="flex flex-wrap gap-1">
                        {ATTR_LIST.filter((a) => obj[a.key]).map((a) => (
                          <span key={a.key} className={`text-xs px-2 py-0.5 rounded-full ${a.badge}`}>
                            {a.label}
                          </span>
                        ))}
                      </div>
                    </td>

                    {/* 등록일 */}
                    <td className="px-4 py-3 text-zinc-500 whitespace-nowrap text-xs">
                      {fmtDate(obj.createdAt)}
                    </td>

                    {/* 액션 */}
                    <td className="px-4 py-3 whitespace-nowrap">
                      {deleteId === obj.id ? (
                        <div className="flex items-center gap-2">
                          <span className="text-xs text-zinc-400">삭제할까요?</span>
                          <button
                            onClick={() => handleDelete(obj.id)}
                            className="text-xs px-2 py-1 bg-red-700 hover:bg-red-600 text-white rounded transition-colors"
                          >
                            삭제
                          </button>
                          <button
                            onClick={() => setDeleteId(null)}
                            className="text-xs px-2 py-1 bg-zinc-700 hover:bg-zinc-600 text-zinc-300 rounded transition-colors"
                          >
                            취소
                          </button>
                        </div>
                      ) : (
                        <div className="flex gap-2">
                          <button
                            onClick={() => openEdit(obj)}
                            className="text-xs px-3 py-1 bg-zinc-700 hover:bg-zinc-600 text-zinc-200 rounded transition-colors"
                          >
                            수정
                          </button>
                          <button
                            onClick={() => setDeleteId(obj.id)}
                            className="text-xs px-3 py-1 bg-zinc-800 hover:bg-red-900/50 text-zinc-400 hover:text-red-300 rounded transition-colors"
                          >
                            삭제
                          </button>
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* ── 추가/수정 모달 ── */}
      {modalOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm"
          onClick={closeModal}
        >
          <div
            className="bg-zinc-900 border border-zinc-700 rounded-2xl shadow-2xl w-full max-w-md mx-4 overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            {/* 모달 헤더 */}
            <div className="flex items-center justify-between px-5 py-4 border-b border-zinc-800">
              <h2 className="font-semibold text-base">
                {editTarget ? '물체 수정' : '물체 추가'}
              </h2>
              <button
                onClick={closeModal}
                className="text-zinc-400 hover:text-zinc-200 text-xl leading-none transition-colors"
              >
                ×
              </button>
            </div>

            {/* 폼 */}
            <form onSubmit={handleSubmit} className="p-5 flex flex-col gap-4 overflow-y-auto max-h-[80vh]">

              {/* 이름 */}
              <Field label="이름" required>
                <input
                  required
                  value={form.name}
                  onChange={(e) => setField('name', e.target.value)}
                  className={inputCls}
                  placeholder="예: pen, cup, bottle"
                />
              </Field>

              {/* 클래스 ID */}
              <Field label="클래스 ID" required>
                <input
                  required
                  type="number"
                  min={0}
                  value={form.classId}
                  onChange={(e) => setField('classId', Number(e.target.value))}
                  className={inputCls}
                />
              </Field>

              {/* 홈 좌표 */}
              <Field label="홈 위치 (m)">
                <div className="grid grid-cols-3 gap-2">
                  {(['homeX', 'homeY', 'homeZ'] as const).map((axis) => (
                    <div key={axis} className="flex flex-col gap-1">
                      <span className="text-xs text-zinc-600 uppercase text-center">
                        {axis.replace('home', '')}
                      </span>
                      <input
                        type="number"
                        step="0.01"
                        value={form[axis]}
                        onChange={(e) => setField(axis, Number(e.target.value))}
                        className={inputCls}
                      />
                    </div>
                  ))}
                </div>
              </Field>

              {/* 변위 임계값 */}
              <Field label="변위 임계값 (m)">
                <input
                  type="number"
                  step="0.01"
                  min={0}
                  value={form.displacementThreshold}
                  onChange={(e) => setField('displacementThreshold', Number(e.target.value))}
                  className={inputCls}
                />
              </Field>

              {/* 속성 */}
              <Field label="속성">
                <div className="grid grid-cols-2 gap-2 mt-0.5">
                  {ATTR_LIST.map(({ key, label }) => (
                    <label key={key} className="flex items-center gap-2 cursor-pointer select-none">
                      <input
                        type="checkbox"
                        checked={form[key] as boolean}
                        onChange={(e) => setField(key, e.target.checked)}
                        className="w-4 h-4 accent-cyan-600 rounded"
                      />
                      <span className="text-sm text-zinc-300">{label}</span>
                    </label>
                  ))}
                </div>
              </Field>

              {/* 버튼 */}
              <div className="flex gap-3 pt-1">
                <button
                  type="button"
                  onClick={closeModal}
                  className="flex-1 py-2 bg-zinc-800 hover:bg-zinc-700 text-zinc-300 text-sm rounded-lg transition-colors"
                >
                  취소
                </button>
                <button
                  type="submit"
                  disabled={saving}
                  className="flex-1 py-2 bg-cyan-700 hover:bg-cyan-600 disabled:opacity-50 text-white text-sm font-medium rounded-lg transition-colors"
                >
                  {saving ? '저장 중…' : editTarget ? '수정 완료' : '추가하기'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
