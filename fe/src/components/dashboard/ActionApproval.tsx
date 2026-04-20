// ──────────────────────────────────────────────
// ActionApproval (개편됨: ActiveTaskAlert) — 로봇 작업 진행 알림 및 취소
//
// 🔰 쉬운 설명:
// 로봇이 작업을 시작할 때 모든 것을 일일이 허락받지 않고
// "현재 작업 진행 중"이라는 알림만 띄웁니다.
// 위험하거나 원치 않는 작업일 때만 [작업 취소]를 누를 수 있습니다.
// 전역 화면(우측 하단)에 플로팅 모달 형태로 표시됩니다.
// ──────────────────────────────────────────────

import { useState, useCallback } from 'react';
import { Loader2, X } from 'lucide-react';
import { useActionStore } from '@/stores/useActionStore';
import { confirmAction } from '@/api/robot';
import type { PendingAction } from '@/stores/useActionStore';

export function ActionApproval() {
  const pendingActions = useActionStore((s) => s.pendingActions);
  const removePendingAction = useActionStore((s) => s.removePendingAction);
  const addLog = useActionStore((s) => s.addLog);

  if (pendingActions.length === 0) return null;

  return (
    <div className="fixed bottom-6 right-6 z-[100] flex flex-col gap-3 w-[340px] pointer-events-none">
      {pendingActions.map((action) => (
        <ActionCard
          key={action.taskId}
          action={action}
          onCancel={(taskId) => {
            removePendingAction(taskId);
            addLog({
              level: 'warn',
              message: `작업 강제 취소됨: ${action.action}${action.targetObject ? ` → ${action.targetObject}` : ''}`,
            });
          }}
          onDismiss={(taskId) => removePendingAction(taskId)}
        />
      ))}
    </div>
  );
}

/** 개별 진행 중 액션 카드 */
function ActionCard({
  action,
  onCancel,
  onDismiss,
}: {
  action: PendingAction;
  onCancel: (taskId: string) => void;
  onDismiss: (taskId: string) => void;
}) {
  const [isLoading, setIsLoading] = useState(false);

  const handleCancel = useCallback(async () => {
    if (isLoading) return;
    setIsLoading(true);
    try {
      // 로봇에게 취소(cancel) 명령 전달
      await confirmAction({ taskId: action.taskId, decision: 'cancel' });
      onCancel(action.taskId);
    } catch {
      // 에러는 apiClient 인터셉터가 처리
    } finally {
      setIsLoading(false);
    }
  }, [action.taskId, isLoading, onCancel]);

  const armLabel = action.arm === 'L' ? '왼팔' : action.arm === 'R' ? '오른팔' : '양팔';

  return (
    <div className="bg-zinc-800 border border-emerald-500/30 rounded-xl p-4 shadow-2xl pointer-events-auto animate-in slide-in-from-right-4 fade-in duration-300">
      {/* 헤더 */}
      <div className="flex items-center gap-2 mb-2">
        <Loader2 size={14} className="text-emerald-400 animate-spin" />
        <span className="text-xs font-medium text-emerald-400">작업 진행 중</span>
        <span className="text-[10px] text-zinc-500 ml-auto bg-zinc-900 px-2 py-0.5 rounded">{armLabel}</span>
        <button 
          onClick={() => onDismiss(action.taskId)}
          className="text-zinc-500 hover:text-zinc-300 ml-1 cursor-pointer"
          title="알림 지우기"
        >
          <X size={14} />
        </button>
      </div>

      {/* 액션 설명 */}
      <p className="text-sm text-zinc-100 mb-1 font-medium leading-tight whitespace-pre-wrap">
        {action.ttsText || action.action}
      </p>
      {action.targetObject && (
        <p className="text-xs text-zinc-400 mb-4">
          대상: <span className="text-zinc-300">{action.targetObject}</span>
        </p>
      )}

      {/* 취소 전용 버튼 */}
      <button
        onClick={handleCancel}
        disabled={isLoading}
        className="w-full flex items-center justify-center gap-1.5 py-2 rounded-lg
          bg-zinc-700/50 hover:bg-red-500/80 hover:text-white text-zinc-300 text-sm font-medium
          transition-colors disabled:opacity-50 cursor-pointer"
        title="진행 중인 작업을 강제로 취소합니다"
      >
        <X size={14} />
        {isLoading ? '취소 처리 중...' : '작업 취소'}
      </button>
    </div>
  );
}
