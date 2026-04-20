import { Canvas } from '@react-three/fiber';
import { OrbitControls, Environment, Grid } from '@react-three/drei';
import { RobotTelemetry } from '@/components/dashboard/RobotTelemetry';
import { SystemLog } from '@/components/dashboard/SystemLog';
import { RobotTwin } from '@/components/dashboard/RobotTwin';
import { DeskEnv } from '@/components/dashboard/DeskEnv';

export default function DashboardPage() {
  return (
    <div className="w-full h-full flex gap-4 overflow-hidden">
      {/* ── Left: 3D Canvas (상) + System Log (하) ── */}
      <section className="flex-1 flex flex-col gap-4 min-w-0 min-h-0">
        {/* 3D Digital Twin */}
        <div className="flex-[7] min-h-0 bg-zinc-900 rounded-xl border border-zinc-800 relative overflow-hidden flex flex-col">
          {/* 우측 상단 안내 배너 */}
          <div className="absolute top-4 left-4 z-10 pointer-events-none">
            <span className="bg-zinc-800/80 text-zinc-300 text-xs px-3 py-1.5 rounded-full border border-zinc-700/50 backdrop-blur-sm">
              쌍팔 로봇 시뮬레이
            </span>
          </div>

          <Canvas orthographic camera={{ position: [0, 1, 0.7], zoom: 1000 }}>
            <color attach="background" args={['#18181b']} />
            <ambientLight intensity={0.8} />
            <directionalLight position={[0, 2, 2]} intensity={2.0} castShadow />
            <directionalLight position={[0, 2, -2]} intensity={0.5} />
            <Environment preset="city" />

            <Grid infiniteGrid position={[0, 0.001, 0]} fadeDistance={4} cellColor="#3f3f46" sectionColor="#52525b" />

            {/* 책상 */}
            <DeskEnv position={[0, 0, 0]} />

            {/* 왼쪽 팔 — 책상 뒤쪽 가장자리, 앞(+Z)을 바라봄 */}
            <RobotTwin side="left" position={[-0.215, 0.69, -0.225]} rotation={[0, -Math.PI / 2, 0]} />

            {/* 오른쪽 팔 — 책상 뒤쪽 가장자리, 앞(+Z)을 바라봄 */}
            <RobotTwin side="right" position={[0.215, 0.69, -0.225]} rotation={[0, -Math.PI / 2, 0]} />

            <OrbitControls makeDefault target={[0, 0.69, -0.225]} minPolarAngle={0} maxPolarAngle={Math.PI / 2 + 0.1} />
          </Canvas>
        </div>

        {/* System Log */}
        <SystemLog />
      </section>

      {/* ── Right: Cameras + Telemetry (전체 높이) ── */}
      <section className="w-[400px] shrink-0 flex flex-col gap-3 min-h-0 overflow-hidden">
        {/* 메인 카메라 */}
        <div className="flex-[3] min-h-0 bg-zinc-900 rounded-xl border border-zinc-800 p-4 flex items-center justify-center overflow-hidden">
          <span className="text-zinc-500">D456 메인 캠 / MJPEG Stream</span>
        </div>

        {/* 손목 카메라 */}
        <div className="flex-[2] min-h-0 grid grid-cols-2 gap-3">
          <div className="bg-zinc-900 rounded-xl border border-zinc-800 p-4 flex items-center justify-center overflow-hidden">
            <span className="text-zinc-500 text-xs">Left Wrist Cam</span>
          </div>
          <div className="bg-zinc-900 rounded-xl border border-zinc-800 p-4 flex items-center justify-center overflow-hidden">
            <span className="text-zinc-500 text-xs">Right Wrist Cam</span>
          </div>
        </div>

        {/* 로봇 텔레메트리 (관절/모드/그립) */}
        <div className="flex-[7] min-h-0 flex flex-col overflow-hidden">
          <RobotTelemetry />
        </div>
      </section>
    </div>
  );
}
