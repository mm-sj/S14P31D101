// ──────────────────────────────────────────────
// EStopOverlay — 긴급 정지 시 화면 전체 경고 오버레이
//
// 🔰 쉬운 설명:
// E-Stop이 활성화되면 화면 가장자리에
// 빨간 테두리 + "EMERGENCY STOP" 경고 문구가 나타납니다.
// 다른 컴포넌트 위에 떠서 "지금 로봇이 멈춰있다"는 걸
// 어디서든 한눈에 알 수 있게 해줍니다.
// ──────────────────────────────────────────────

import { useRobotStore } from '@/stores/useRobotStore';

/**
 * E-Stop 오버레이
 *
 * 🔰 사용법 (루트 레이아웃에 한 번만 놓으면 됨):
 * ```tsx
 * <EStopOverlay />
 * <RouterProvider ... />
 * ```
 */
export function EStopOverlay() {
  const eStopped = useRobotStore((s) => s.eStopped);

  // 정지 상태가 아니면 아무것도 표시하지 않음
  if (!eStopped) return null;

  return (
    <div
      id="e-stop-overlay"
      className="fixed inset-0 z-[9998] pointer-events-none"
      aria-live="assertive"
      role="alert"
    >
      {/* 빨간 테두리 (화면 가장자리) */}
      <div className="absolute inset-0 border-4 border-red-600 rounded-none animate-pulse" />

      {/* 상단 경고 배너 */}
      <div className="absolute top-0 left-0 right-0 flex justify-center pointer-events-none">
        <div className="bg-red-600/95 text-white px-8 py-2 rounded-b-xl shadow-2xl shadow-red-600/50 animate-pulse">
          <span className="text-sm font-bold tracking-widest">
            🚨 EMERGENCY STOP ACTIVE
          </span>
        </div>
      </div>
    </div>
  );
}
