import { useEffect } from 'react';
import { useRobotStore } from '@/stores/useRobotStore';
import { usePerceptionStore } from '@/stores/usePerceptionStore';
import { getCurrentPosture } from '@/api/posture';

const POLL_INTERVAL = 3_000; // 3초

/**
 * 집중모드(focus)에서만 /api/posture/current 를 3초 간격으로 polling.
 * stale 데이터는 버림.
 * WS posture 이벤트가 이미 setPosture를 호출하므로 polling은 보완 역할.
 */
export function usePosturePolling() {
  const mode              = useRobotStore((s) => s.mode);
  const appendHistory     = usePerceptionStore((s) => s.appendPostureHistory);
  const clearHistory      = usePerceptionStore((s) => s.clearPostureHistory);

  // 모드 변경 시 버퍼 초기화
  useEffect(() => {
    clearHistory();
  }, [mode, clearHistory]);

  useEffect(() => {
    if (mode !== 'focus') return;

    async function poll() {
      try {
        const data = await getCurrentPosture();
        if (!data || data.stale) return;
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
