import { Outlet } from "react-router-dom";
import { Sidebar } from "./Sidebar";

export function Layout() {
  return (
    <div className="flex w-full h-screen overflow-hidden bg-zinc-950 text-zinc-50">
      <Sidebar />
      <main className="flex-1 h-full overflow-y-auto p-4">
        <Outlet />
      </main>
    </div>
  );
}
