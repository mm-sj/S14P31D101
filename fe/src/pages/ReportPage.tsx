export default function ReportPage() {
  return (
    <div className="w-full h-full flex flex-col gap-4">
      <header className="flex justify-between items-center bg-zinc-900 p-4 rounded-xl border border-zinc-800 shrink-0">
        <div>
          <h1 className="text-xl font-bold">Posture Report</h1>
          <p className="text-sm text-zinc-400">거북목, 집중 시간 누적 통계 등 리포트</p>
        </div>
      </header>
      <div className="flex-1 bg-zinc-900 rounded-xl border border-zinc-800 p-4 flex items-center justify-center">
        <span className="text-zinc-500">통계 대시보드 및 차트 영역</span>
      </div>
    </div>
  );
}
