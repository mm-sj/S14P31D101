import { Monitor, Boxes, BarChart3 } from "lucide-react";
import { NavLink } from "react-router-dom";

export function Sidebar() {
  return (
    <aside className="w-16 h-screen bg-zinc-900 border-r border-zinc-800 flex flex-col items-center py-4 gap-8 shrink-0">
      <div className="w-10 h-10 bg-zinc-800 rounded-lg flex items-center justify-center font-bold text-xl text-white">
        J
      </div>
      <nav className="flex flex-col gap-4 w-full">
        <NavLink 
          to="/" 
          className={({ isActive }) => `w-full flex justify-center p-3 transition-colors ${isActive ? 'text-white bg-zinc-800' : 'text-zinc-400 hover:text-white hover:bg-zinc-800'}`}
        >
          <Monitor size={24} />
        </NavLink>
        <NavLink 
          to="/objects" 
          className={({ isActive }) => `w-full flex justify-center p-3 transition-colors ${isActive ? 'text-white bg-zinc-800' : 'text-zinc-400 hover:text-white hover:bg-zinc-800'}`}
        >
          <Boxes size={24} />
        </NavLink>
        <NavLink 
          to="/report" 
          className={({ isActive }) => `w-full flex justify-center p-3 transition-colors ${isActive ? 'text-white bg-zinc-800' : 'text-zinc-400 hover:text-white hover:bg-zinc-800'}`}
        >
          <BarChart3 size={24} />
        </NavLink>
      </nav>
    </aside>
  );
}
