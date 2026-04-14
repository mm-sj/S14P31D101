export default function DashboardPage() {
  return (
    <div className="w-full h-full flex flex-col gap-4">
      {/* Header Area */}
      <header className="flex justify-between items-center bg-zinc-900 p-4 rounded-xl border border-zinc-800 shrink-0">
        <div>
          <h1 className="text-xl font-bold">Jabis Control Center</h1>
          <p className="text-sm text-zinc-400">Physical AI Dual-Arm Dashboard</p>
        </div>
        <div className="flex gap-4 items-center">
          {/* 두뇌 스왑 드롭다운 (임시) */}
          <select className="bg-zinc-800 border-zinc-700 rounded px-3 py-2 text-sm outline-none text-white">
            <option>LLM: 7B (Local)</option>
            <option>LLM: 14B (GalaxyBook)</option>
          </select>
          {/* E-Stop 버튼 */}
          <button className="bg-red-600 hover:bg-red-700 text-white font-bold py-2 px-6 rounded-lg transition-colors">
            E-STOP
          </button>
        </div>
      </header>

      {/* Main Grid Area (12 Columns) */}
      <div className="flex-1 grid grid-cols-12 gap-4 min-h-0">
        
        {/* Left: 3D Digital Twin (8/12) */}
        <section className="col-span-8 bg-zinc-900 rounded-xl border border-zinc-800 relative overflow-hidden flex items-center justify-center">
          <span className="text-zinc-500">3D R3F Canvas Area (Y=0 지면 기준)</span>
          {/* 향후 <Canvas> 컴포넌트가 마운트될 위치 */}
        </section>

        {/* Right: Control & Telemetry Panel (4/12) */}
        <section className="col-span-4 flex flex-col gap-4 overflow-y-auto pr-1">
          
          {/* Camera Streams */}
          <div className="bg-zinc-900 rounded-xl border border-zinc-800 p-4 h-48 flex items-center justify-center">
            <span className="text-zinc-500">D456 메인 캠 / MJPEG Stream</span>
          </div>
          <div className="grid grid-cols-2 gap-4">
            <div className="bg-zinc-900 rounded-xl border border-zinc-800 p-4 h-32 flex items-center justify-center">
              <span className="text-zinc-500 text-xs">Left Wrist Cam</span>
            </div>
            <div className="bg-zinc-900 rounded-xl border border-zinc-800 p-4 h-32 flex items-center justify-center">
              <span className="text-zinc-500 text-xs">Right Wrist Cam</span>
            </div>
          </div>

          {/* Telemetry Status */}
          <div className="bg-zinc-900 rounded-xl border border-zinc-800 p-4 flex-1">
            <h3 className="font-semibold mb-3">System Status</h3>
            <div className="space-y-2 text-sm">
              <div className="flex justify-between"><span className="text-zinc-400">Task:</span> <span>idle</span></div>
              <div className="flex justify-between"><span className="text-zinc-400">Left Arm:</span> <span className="text-green-400">ready</span></div>
              <div className="flex justify-between"><span className="text-zinc-400">Right Arm:</span> <span className="text-green-400">ready</span></div>
            </div>
          </div>

          {/* Action Modes */}
          <div className="grid grid-cols-2 gap-2 shrink-0">
            <button className="bg-zinc-800 hover:bg-zinc-700 py-3 rounded-lg border border-zinc-700 transition-colors text-white">집중 모드</button>
            <button className="bg-zinc-800 hover:bg-zinc-700 py-3 rounded-lg border border-zinc-700 transition-colors text-white">영화 모드</button>
            <button className="bg-zinc-800 hover:bg-zinc-700 py-3 rounded-lg border border-zinc-700 transition-colors text-white">게임 모드</button>
            <button className="bg-zinc-800 hover:bg-zinc-700 py-3 rounded-lg border border-zinc-700 transition-colors text-white">퇴근 모드</button>
          </div>
        </section>
      </div>
    </div>
  );
}
