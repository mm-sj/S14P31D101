import { useEffect } from 'react';
import { useRobotStore } from '@/stores/useRobotStore';
import { usePerceptionStore } from '@/stores/usePerceptionStore';
import { getCurrentPosture } from '@/api/posture';

const POLL_INTERVAL = 3_000; // 3초

/**
 * 집중모드(focus) + 세션 실행 중일 때만 polling.
 * pause 중엔 append 건너뜀.
 */
export function usePosturePolling() {
  const mode       = useRobotStore((s) => s.mode);
  const isRunning  = usePerceptionStore((s) => s.focusSessionRunning);
  const appendHistory          = usePerceptionStore((s) => s.appendPostureHistory);
  const clearHistory           = usePerceptionStore((s) => s.clearPostureHistory);
  const setFocusSessionRunning = usePerceptionStore((s) => s.setFocusSessionRunning);

  // 모드 변경 시 세션 초기화
  useEffect(() => {
    setFocusSessionRunning(false);
    clearHistory();
  }, [mode, clearHistory, setFocusSessionRunning]);

  useEffect(() => {
    if (mode !== 'focus') return;

    async function poll() {
      try {
        const data = await getCurrentPosture();
        if (!data || data.stale) return;
        // 세션 실행 중일 때만 히스토리 추가
        if (!usePerceptionStore.getState().focusSessionRunning) return;
        appendHistory({
          t:        Date.now(),
          pitchDeg: data.pitchDeg,
          status:   data.mainStatus,
        });
      } catch {
        // 네트워크 오류 시 조용히 무시
      }
    }

    poll();
    const id = setInterval(poll, POLL_INTERVAL);
    return () => clearInterval(id);
  }, [mode, appendHistory]);
}
