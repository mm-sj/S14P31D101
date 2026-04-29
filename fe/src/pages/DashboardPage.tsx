import { Canvas } from '@react-three/fiber';
import { OrbitControls, Environment, Grid } from '@react-three/drei';
import { RobotTelemetry } from '@/components/dashboard/RobotTelemetry';
import { SystemLog } from '@/components/dashboard/SystemLog';
import { RobotTwin } from '@/components/dashboard/RobotTwin';
import { DeskEnv } from '@/components/dashboard/DeskEnv';
import { DetectionBoxes } from '@/components/dashboard/DetectionBoxes';
import { CameraStream } from '@/components/dashboard/CameraStream';
import { usePerceptionStore } from '@/stores/usePerceptionStore';

// [DEV ONLY] bbox 테스트용 mock 주입 — Jetson 연결 후 제거
const MOCK_DETECTIONS = [
  { objectId: 'obj_001', name: 'cup', confidence: 0.92, position3d: { x: 0.1, y: 0.05, z: 0.12 }, isDisplaced: false, bbox: [40, 30, 160, 130] as [number, number, number, number] },
  { objectId: 'obj_002', name: 'scissors', confidence: 0.78, position3d: { x: -0.15, y: -0.05, z: 0.03 }, isDisplaced: true, bbox: [180, 80, 280, 180] as [number, number, number, number] },
];

export default function DashboardPage() {
  const setDetections = usePerceptionStore((s) => s.setDetections);

  return (
    <div className="w-full h-full flex gap-4 overflow-hidden">
      {/* ── Left: 3D Canvas (상) + System Log (하) ── */}
      <section className="flex-1 flex flex-col gap-4 min-w-0 min-h-0">
        {/* 3D Digital Twin */}
        <div className="flex-[7] min-h-0 bg-zinc-900 rounded-xl border border-zinc-800 relative overflow-hidden flex flex-col">
          {/* 우측 상단 안내 배너 */}
          <div className="absolute top-4 left-4 z-10 pointer-events-none">
            <span className="bg-zinc-800/80 text-zinc-300 text-xs px-3 py-1.5 rounded-full border border-zinc-700/50 backdrop-blur-sm">
              로봇 시뮬레이터
            </span>
          </div>

          <Canvas orthographic camera={{ position: [0, 1, 0.9], zoom: 700 }}>
            <color attach="background" args={['#18181b']} />
            <ambientLight intensity={0.8} />
            <directionalLight position={[0, 2, 2]} intensity={2.0} castShadow />
            <directionalLight position={[0, 2, -2]} intensity={0.5} />
            <Environment preset="city" />

            <Grid infiniteGrid position={[0, -0.7, 0]} fadeDistance={4} cellColor="#3f3f46" sectionColor="#52525b" />

            {/* 책상 */}
            <DeskEnv position={[0, 0, 0]} />

            {/* 왼쪽 팔 — 동쪽(+X)을 바라봄 */}
            <RobotTwin side="left" position={[-0.55, 0, 0.12]} rotation={[0, 0, 0]} />

            {/* 오른쪽 팔 — 서쪽(-X)을 바라봄 */}
            <RobotTwin side="right" position={[0.55, 0, 0.12]} rotation={[0, Math.PI, 0]} />

            {/* 인식된 물체 3D 바운딩 박스 */}
            <DetectionBoxes />

            <OrbitControls makeDefault target={[0, 0, 0.12]} minPolarAngle={0} maxPolarAngle={Math.PI / 2 + 0.1} />
          </Canvas>
        </div>

        {/* System Log */}
        <SystemLog />
      </section>

      {/* ── Right: Cameras + Telemetry (전체 높이) ── */}
      <section className="w-[400px] shrink-0 flex flex-col gap-3 min-h-0 overflow-hidden">
        {/* [DEV] bbox 테스트 버튼 — Jetson 연결 후 제거 */}
        <div className="flex gap-2">
          <button onClick={() => setDetections(MOCK_DETECTIONS)} className="text-xs px-2 py-1 bg-cyan-800 text-cyan-200 rounded">bbox ON</button>
          <button onClick={() => setDetections([])} className="text-xs px-2 py-1 bg-zinc-700 text-zinc-300 rounded">bbox OFF</button>
        </div>

        {/* 메인 카메라 (1호기 탑뷰 + 정면) */}
        <div className="flex-[3] min-h-0 grid grid-cols-2 gap-3">
          <CameraStream src="/api/vision/stream/top" label="Top View" />
          <CameraStream src="/api/vision/stream/front" label="Front (D456)" />
        </div>

        {/* 손목 카메라 (2호기 양팔) */}
        <div className="flex-[2] min-h-0 grid grid-cols-2 gap-3">
          <CameraStream src="/api/vision/stream/arm-left" label="Left Wrist" />
          <CameraStream src="/api/vision/stream/arm-right" label="Right Wrist" />
        </div>

        {/* 로봇 텔레메트리 (관절/모드/그립) */}
        <div className="flex-[7] min-h-0 flex flex-col overflow-hidden">
          <RobotTelemetry />
        </div>
      </section>
    </div>
  );
}
