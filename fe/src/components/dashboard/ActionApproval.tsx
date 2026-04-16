// ──────────────────────────────────────────────
// ActionApproval — 로봇 액션 승인/취소 팝업
//
// 🔰 쉬운 설명:
// 로봇이 "머그컵을 집을까요?" 라고 물어볼 때
// 사람이 [승인] 또는 [취소]를 선택하는 UI
// ──────────────────────────────────────────────

import { useState, useCallback } from 'react';
import { Check, X } from 'lucide-react';
import { useActionStore } from '@/stores/useActionStore';
import { confirmAction } from '@/api/robot';
import type { PendingAction } from '@/stores/useActionStore';

export function ActionApproval() {
  const pendingActions = useActionStore((s) => s.pendingActions);
  const removePendingAction = useActionStore((s) => s.removePendingAction);
  const addLog = useActionStore((s) => s.addLog);

  if (pendingActions.length === 0) return null;

  return (
    <div className="space-y-2">
      {pendingActions.map((action) => (
        <ActionCard
          key={action.taskId}
          action={action}
          onDecision={(taskId, decision) => {
            removePendingAction(taskId);
            addLog({
              level: 'info',
              message: `액션 ${decision === 'confirm' ? '승인' : '취소'}: ${action.action}${action.targetObject ? ` → ${action.targetObject}` : ''}`,
            });
          }}
        />
      ))}
    </div>
  );
}

/** 개별 액션 카드 */
function ActionCard({
  action,
  onDecision,
}: {
  action: PendingAction;
  onDecision: (taskId: string, decision: 'confirm' | 'cancel') => void;
}) {
  const [isLoading, setIsLoading] = useState(false);

  const handleDecision = useCallback(
    async (decision: 'confirm' | 'cancel') => {
      if (isLoading) return;
      setIsLoading(true);
      try {
        await confirmAction({ taskId: action.taskId, decision });
        onDecision(action.taskId, decision);
      } catch {
        // 에러는 apiClient 인터셉터가 처리
      } finally {
        setIsLoading(false);
      }
    },
    [action.taskId, isLoading, onDecision],
  );

  const armLabel =
    action.arm === 'L' ? '왼팔' : action.arm === 'R' ? '오른팔' : '양팔';

  return (
    <div className="bg-zinc-800 border border-amber-500/30 rounded-xl p-4 animate-in slide-in-from-right">
      {/* 헤더 */}
      <div className="flex items-center gap-2 mb-2">
        <span className="w-2 h-2 bg-amber-400 rounded-full animate-pulse" />
        <span className="text-xs font-medium text-amber-400">승인 대기</span>
        <span className="text-xs text-zinc-500 ml-auto">{armLabel}</span>
      </div>

      {/* 액션 설명 */}
      <p className="text-sm text-zinc-200 mb-1 font-medium">
        {action.ttsText || action.action}
      </p>
      {action.targetObject && (
        <p className="text-xs text-zinc-400 mb-3">
          대상: <span className="text-zinc-300">{action.targetObject}</span>
        </p>
      )}

      {/* 승인/취소 버튼 */}
      <div className="flex gap-2">
        <button
          onClick={() => handleDecision('confirm')}
          disabled={isLoading}
          className="flex-1 flex items-center justify-center gap-1.5 py-2 rounded-lg
            bg-emerald-600 hover:bg-emerald-500 text-white text-sm font-medium
            transition-colors disabled:opacity-50 cursor-pointer"
        >
          <Check size={14} />
          승인
        </button>
        <button
          onClick={() => handleDecision('cancel')}
          disabled={isLoading}
          className="flex-1 flex items-center justify-center gap-1.5 py-2 rounded-lg
            bg-zinc-700 hover:bg-zinc-600 text-zinc-300 text-sm font-medium
            transition-colors disabled:opacity-50 cursor-pointer"
        >
          <X size={14} />
          취소
        </button>
      </div>
    </div>
  );
}
