import { Outlet } from "react-router-dom";
import { GNB } from "./GNB";
import { useMinViewport } from "@/hooks/useMinViewport";

export function Layout() {
  const isViewportValid = useMinViewport();

  // 최소 해상도 미달 → 안내 화면
  if (!isViewportValid) {
    return (
      <div className="flex items-center justify-center h-screen bg-zinc-950 text-zinc-50 p-8">
        <div className="text-center space-y-3">
          <span className="material-symbols-outlined opacity-80 mb-4" style={{ fontSize: '64px' }}>computer</span>
          <h2 className="text-lg font-bold">최소 1280×720 해상도 필요</h2>
          <p className="text-sm text-zinc-400">
            Jabis는 최소 1280×720 해상도의<br />
            데스크톱 모니터에 최적화되어 있습니다.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-col w-full h-screen overflow-hidden bg-zinc-950 text-zinc-50">
      <GNB />
      <main className="flex-1 overflow-hidden p-4">
        <Outlet />
      </main>
    </div>
  );
}
