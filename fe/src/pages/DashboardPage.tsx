import { ActionApproval } from '@/components/dashboard/ActionApproval';
import { PerceptionInfo } from '@/components/dashboard/PerceptionInfo';
import { BottomPanel } from '@/components/dashboard/BottomPanel';

export default function DashboardPage() {
  return (
    <div className="w-full h-full flex flex-col gap-4 overflow-hidden">
      {/* ── Top Row: 3D Canvas + Right Panel (전체의 ~70%) ── */}
      <div className="flex-[7] flex gap-4 min-h-0">
        {/* 3D Digital Twin (남은 공간 전부 차지) */}
        <section className="flex-1 bg-zinc-900 rounded-xl border border-zinc-800 relative overflow-hidden flex items-center justify-center min-w-0">
          <span className="text-zinc-500">3D R3F Canvas Area (Y=0 지면 기준)</span>
          {/* 향후 <Canvas> 컴포넌트가 마운트될 위치 */}
        </section>

        {/* Right: Control & Telemetry Panel (400px 고정, 스크롤 없음) */}
        <section className="w-[400px] shrink-0 flex flex-col gap-3 min-h-0 h-full overflow-hidden">
          {/* 액션 승인 대기 (대기 중일 때만 표시) */}
          <ActionApproval />

          {/* Camera Streams — flex 비율로 세로 공간에 맞춤 */}
          <div className="flex-[3] min-h-0 bg-zinc-900 rounded-xl border border-zinc-800 p-4 flex items-center justify-center overflow-hidden">
            <span className="text-zinc-500">D456 메인 캠 / MJPEG Stream</span>
          </div>
          <div className="flex-[2] min-h-0 grid grid-cols-2 gap-3">
            <div className="bg-zinc-900 rounded-xl border border-zinc-800 p-4 flex items-center justify-center overflow-hidden">
              <span className="text-zinc-500 text-xs">Left Wrist Cam</span>
            </div>
            <div className="bg-zinc-900 rounded-xl border border-zinc-800 p-4 flex items-center justify-center overflow-hidden">
              <span className="text-zinc-500 text-xs">Right Wrist Cam</span>
            </div>
          </div>

          {/* User Status (자세 & 졸음 — 남은 공간 채움) */}
          <div className="flex-[2] min-h-0 flex flex-col overflow-hidden">
            <PerceptionInfo />
          </div>
        </section>
      </div>

      {/* ── Bottom Row: Task Queue + Objects + System Log (전체의 ~30%) ── */}
      <BottomPanel />
    </div>
  );
}
