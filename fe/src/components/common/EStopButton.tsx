// ──────────────────────────────────────────────
// EStopButton — 긴급 정지 버튼 컴포넌트
//
// 🔰 쉬운 설명:
// 로봇에 문제가 생겼을 때 누르는 "비상 정지 버튼"입니다.
// - 빨간 버튼을 누르면 → 로봇이 즉시 멈춤
// - 다시 누르면 → 정지 해제 (로봇 다시 작동 가능)
// - 정지 상태에서는 화면 전체에 빨간 테두리 + 경고가 표시됨
// ──────────────────────────────────────────────

import { useState, useCallback } from 'react';
import { triggerEStop, resumeEStop } from '@/api/robot';
import { useRobotStore } from '@/stores/useRobotStore';
import { useSystemStore } from '@/stores/useSystemStore';

/**
 * E-Stop 긴급 정지 버튼
 *
 * 🔰 사용법:
 * ```tsx
 * <EStopButton />
 * ```
 *
 * 이 버튼이 하는 일:
 * 1. 클릭하면 백엔드에 "로봇 멈춰!" 요청을 보냄 (POST /api/e-stop)
 * 2. 이미 멈춰있으면 "다시 움직여도 돼!" 요청을 보냄 (POST /api/e-stop/resume)
 * 3. 요청 결과를 Zustand 스토어에 저장 → 다른 컴포넌트도 알 수 있음
 */
export function EStopButton() {
  // ── 정지 상태 구독 ──
  const eStopped = useRobotStore((s) => s.eStopped);
  const setRobotEStopped = useRobotStore((s) => s.setEStopped);
  const setSystemEStopped = useSystemStore((s) => s.setEStopped);

  // ── 로딩 상태 (버튼 연타 방지) ──
  const [isLoading, setIsLoading] = useState(false);

  // ── 버튼 클릭 핸들러 ──
  const handleClick = useCallback(async () => {
    if (isLoading) return; // 이미 처리 중이면 무시

    setIsLoading(true);
    try {
      if (eStopped) {
        // 현재 정지 상태 → 복귀 요청
        await resumeEStop();
        setRobotEStopped(false);
        setSystemEStopped(false);
      } else {
        // 현재 작동 중 → 정지 요청
        await triggerEStop();
        setRobotEStopped(true);
        setSystemEStopped(true);
      }
    } catch {
      // 에러는 apiClient 인터셉터가 토스트로 이미 처리함
      // 여기서는 상태만 롤백하지 않음 (서버 상태가 진짜이므로)
    } finally {
      setIsLoading(false);
    }
  }, [eStopped, isLoading, setRobotEStopped, setSystemEStopped]);

  return (
    <button
      id="e-stop-button"
      onClick={handleClick}
      disabled={isLoading}
      className={`
        relative overflow-hidden
        font-bold py-2 px-6 rounded-lg
        text-white text-sm tracking-wider
        transition-all duration-200
        select-none cursor-pointer
        disabled:opacity-60 disabled:cursor-not-allowed
        ${eStopped
          ? // 정지 상태: 맥박처럼 깜빡이는 주황 버튼
          'bg-amber-600 hover:bg-amber-500 shadow-lg shadow-amber-600/30'
          : // 정상 상태: 진한 빨간 버튼
          'bg-red-600 hover:bg-red-700 active:scale-95 shadow-lg shadow-red-600/20'
        }
      `}
      title={eStopped ? '클릭하여 긴급 정지를 해제합니다' : '클릭하여 로봇을 긴급 정지합니다'}
    >
      {/* 정지 상태일 때 맥박 애니메이션 */}
      {eStopped && (
        <span className="absolute inset-0 rounded-lg animate-ping bg-amber-500/30" />
      )}

      <span className="relative z-10 flex items-center gap-2">
        {isLoading ? (
          // 로딩 스피너
          <svg className="animate-spin h-4 w-4" viewBox="0 0 24 24" fill="none">
            <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
            <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
          </svg>
        ) : eStopped ? (
          'RESUME'
        ) : (
          'E-STOP'
        )}
      </span>
    </button>
  );
}
