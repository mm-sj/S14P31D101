import { useRef, useEffect } from 'react';
import { Canvas } from '@react-three/fiber';
import { OrbitControls, Environment, Grid } from '@react-three/drei';
import { RobotTelemetry } from '@/components/dashboard/RobotTelemetry';
import { SystemLog } from '@/components/dashboard/SystemLog';
import { RobotTwin } from '@/components/dashboard/RobotTwin';
import { DeskEnv } from '@/components/dashboard/DeskEnv';
import { DetectionBoxes } from '@/components/dashboard/DetectionBoxes';
import { CameraStream } from '@/components/dashboard/CameraStream';
import { PostureChart } from '@/components/dashboard/PostureChart';
import { PosturePanel } from '@/components/dashboard/PosturePanel';
import { FocusTimer } from '@/components/dashboard/FocusTimer';
import { DrowsinessCard } from '@/components/dashboard/DrowsinessCard';
import { DisplacedObjectsCard } from '@/components/dashboard/DisplacedObjectsCard';
import { usePerceptionStore } from '@/stores/usePerceptionStore';
import { useRobotStore } from '@/stores/useRobotStore';
import { usePosturePolling } from '@/hooks/usePosturePolling';

// [DEV ONLY] 자세 추이 mock — Jetson 연결 후 제거
import type { PosturePoint } from '@/types/robot';

function generateMockPostureHistory(): PosturePoint[] {
  const now = Date.now();
  const points: PosturePoint[] = [];
  for (let i = 59; i >= 0; i--) {
    const t = now - i * 3000; // 3초 간격, 약 3분치
    const progress = 1 - i / 59;    // 0→1 (뒤로 갈수록 피로도 증가)
    const base = -8 - progress * 18; // -8° → -26°
    const pitchDeg = base + (Math.random() - 0.5) * 4;
    const status: PosturePoint['status'] =
      pitchDeg < -22 ? 'turtle_neck' :
        pitchDeg < -15 ? 'warning' : 'normal';
    points.push({ t, pitchDeg, status });
  }
  return points;
}

// [DEV ONLY] bbox 테스트용 mock 주입 — Jetson 연결 후 제거
// size3d.h 다양한 케이스 검증: 5cm / 10cm / 20cm / null(fallback 8cm)
const MOCK_DETECTIONS = [
  { objectId: 'obj_001', name: 'pen', confidence: 0.95, position3d: { x: -0.18, y: 0.10, z: 0.50 }, isDisplaced: false, size3d: { h: 0.05 }, bbox: [20, 20, 80, 80] as [number, number, number, number] },
  { objectId: 'obj_002', name: 'cup', confidence: 0.92, position3d: { x: -0.06, y: 0.05, z: 0.45 }, isDisplaced: false, size3d: { h: 0.10 }, bbox: [100, 30, 180, 130] as [number, number, number, number] },
  { objectId: 'obj_003', name: 'bottle', confidence: 0.88, position3d: { x: 0.06, y: 0.00, z: 0.35 }, isDisplaced: true, size3d: { h: 0.20 }, bbox: [200, 10, 280, 200] as [number, number, number, number] },
  { objectId: 'obj_004', name: 'scissors', confidence: 0.78, position3d: { x: 0.18, y: -0.05, z: 0.55 }, isDisplaced: false, /* size3d 없음 → 8cm fallback */ bbox: [300, 80, 380, 160] as [number, number, number, number] },
];

export default function DashboardPage() {
  const setDetections = usePerceptionStore((s) => s.setDetections);
  const mode = useRobotStore((s) => s.mode);
  const bboxIntervalRef = useRef<ReturnType<typeof setInterval> | null>(null);
  usePosturePolling();

  useEffect(() => {
    return () => {
      if (bboxIntervalRef.current) clearInterval(bboxIntervalRef.current);
    };
  }, []);

  return (
    <div className="w-full h-full flex gap-4 overflow-hidden">
      {/* ── Left: 3D Canvas (상) + System Log (하) ── */}
      <section className="flex-1 flex flex-col gap-4 min-w-0 min-h-0">
        {/* 3D Digital Twin */}
        <div className="flex-[7] min-h-0 bg-zinc-900 rounded-xl border border-zinc-800 relative overflow-hidden flex flex-col">
          {/* 로봇 시뮬레이터 배지 */}
          <div className="absolute top-4 left-4 z-10 pointer-events-none">
            <span className="bg-zinc-800/80 text-zinc-300 text-xs px-3 py-1.5 rounded-full border border-zinc-700/50 backdrop-blur-sm">
              로봇 시뮬레이터
            </span>
          </div>

          <Canvas
            orthographic
            camera={{ position: [0, 1, 0.9], zoom: 700 }}
            dpr={[1, 1.5]}
            gl={{ antialias: true, powerPreference: 'high-performance' }}
            performance={{ min: 0.5 }}
          >
            <color attach="background" args={['#18181b']} />
            <ambientLight intensity={0.8} />
            <directionalLight position={[0, 2, 2]} intensity={2.0} castShadow shadow-mapSize={[512, 512]} />
            <directionalLight position={[0, 2, -2]} intensity={0.5} />
            <Environment preset="city" />

            <Grid infiniteGrid position={[0, -0.7, 0]} fadeDistance={4} cellColor="#3f3f46" sectionColor="#52525b" />

            <DeskEnv position={[0, 0, 0]} />

            <RobotTwin side="left" position={[-0.55, 0, 0.12]} rotation={[0, 0, 0]} />
            <RobotTwin side="right" position={[0.55, 0, 0.12]} rotation={[0, Math.PI, 0]} />

            <DetectionBoxes />

            <OrbitControls makeDefault target={[0, 0, 0.12]} minPolarAngle={0} maxPolarAngle={Math.PI / 2 + 0.1} />
          </Canvas>
        </div>

        {/* 집중·게임모드: 실시간 자세 추이 / 그 외: System Log */}
        {mode === 'focus' || mode === 'game' ? (
          <div className="flex-[3] min-h-0 bg-zinc-900 rounded-xl border border-zinc-800 overflow-hidden">
            <PostureChart />
          </div>
        ) : (
          <SystemLog />
        )}
      </section>

      {/* [DEV] 플로팅 테스트 패널 — Jetson 연결 후 제거 */}
      <div className="fixed bottom-4 left-1/2 -translate-x-1/2 z-50 flex items-center gap-2 px-3 py-2 bg-zinc-900/90 border border-zinc-700/60 rounded-full shadow-2xl backdrop-blur-sm pointer-events-auto">
        <span className="text-[10px] text-zinc-600 font-mono uppercase tracking-widest select-none pr-1">DEV</span>
        <button onClick={() => {
          if (bboxIntervalRef.current) clearInterval(bboxIntervalRef.current);
          setDetections([...MOCK_DETECTIONS]);
          bboxIntervalRef.current = setInterval(() => setDetections([...MOCK_DETECTIONS]), 500);
        }} className="text-xs px-2.5 py-1 bg-cyan-800 hover:bg-cyan-700 text-cyan-200 rounded-full transition-colors">bbox ON</button>
        <button onClick={() => {
          if (bboxIntervalRef.current) { clearInterval(bboxIntervalRef.current); bboxIntervalRef.current = null; }
          setDetections([]);
        }} className="text-xs px-2.5 py-1 bg-zinc-700 hover:bg-zinc-600 text-zinc-300 rounded-full transition-colors">bbox OFF</button>
        <div className="w-px h-4 bg-zinc-700" />
        <button onClick={() => usePerceptionStore.setState({ postureHistory: generateMockPostureHistory() })} className="text-xs px-2.5 py-1 bg-purple-800 hover:bg-purple-700 text-purple-200 rounded-full transition-colors">자세 ON</button>
        <button onClick={() => usePerceptionStore.setState({ postureHistory: [] })} className="text-xs px-2.5 py-1 bg-zinc-700 hover:bg-zinc-600 text-zinc-300 rounded-full transition-colors">자세 OFF</button>
        <div className="w-px h-4 bg-zinc-700" />
        <button onClick={() => usePerceptionStore.setState({ drowsiness: { isDrowsy: true, earValue: 0.18, closedDuration: 2.4 } })} className="text-xs px-2.5 py-1 bg-red-900 hover:bg-red-800 text-red-200 rounded-full transition-colors">졸음 ON</button>
        <button onClick={() => usePerceptionStore.setState({ drowsiness: { isDrowsy: false, earValue: 0.35, closedDuration: 0 } })} className="text-xs px-2.5 py-1 bg-zinc-700 hover:bg-zinc-600 text-zinc-300 rounded-full transition-colors">졸음 OFF</button>
      </div>

      {/* ── Right: 모드별 패널 ── */}
      <section
        key={mode}
        className="w-[400px] shrink-0 flex flex-col gap-3 min-h-0 overflow-hidden"
      >

        {mode === 'focus' ? (
          /* ── 집중모드: 졸음감지 + 자세수치 + 타이머 + 시스템로그 ── */
          <>
            <div className="sc-panel flex-[3] min-h-0 bg-zinc-900 rounded-xl border border-zinc-800 overflow-hidden" style={{ animationDelay: '0ms' }}>
              <DrowsinessCard />
            </div>
            <div className="sc-panel flex-[4] min-h-0 bg-zinc-900 rounded-xl border border-zinc-800 overflow-hidden" style={{ animationDelay: '65ms' }}>
              <PosturePanel />
            </div>
            <div className="sc-panel flex-[3] min-h-0 bg-zinc-900 rounded-xl border border-zinc-800 overflow-hidden" style={{ animationDelay: '130ms' }}>
              <FocusTimer />
            </div>
            <div className="sc-panel flex-[2] min-h-0 flex flex-col overflow-hidden" style={{ animationDelay: '195ms' }}>
              <SystemLog />
            </div>
          </>
        ) : mode === 'movie' ? (
          /* ── 영화모드: 졸음감지 + 자세수치 + 타이머 + 시스템로그 ── */
          <>
            <div className="sc-panel flex-[3] min-h-0 bg-zinc-900 rounded-xl border border-zinc-800 overflow-hidden" style={{ animationDelay: '0ms' }}>
              <DrowsinessCard />
            </div>
            <div className="sc-panel flex-[4] min-h-0 bg-zinc-900 rounded-xl border border-zinc-800 overflow-hidden" style={{ animationDelay: '65ms' }}>
              <PosturePanel />
            </div>
            <div className="sc-panel flex-[3] min-h-0 bg-zinc-900 rounded-xl border border-zinc-800 overflow-hidden" style={{ animationDelay: '130ms' }}>
              <FocusTimer />
            </div>
            <div className="sc-panel flex-[2] min-h-0 flex flex-col overflow-hidden" style={{ animationDelay: '195ms' }}>
              <SystemLog />
            </div>
          </>
        ) : mode === 'game' ? (
          /* ── 게임모드: 물체감지 + 세션타이머 + 시스템로그 ── */
          <>
            <div className="sc-panel flex-[4] min-h-0 bg-zinc-900 rounded-xl border border-zinc-800 overflow-hidden" style={{ animationDelay: '0ms' }}>
              <DisplacedObjectsCard />
            </div>
            <div className="sc-panel flex-[3] min-h-0 bg-zinc-900 rounded-xl border border-zinc-800 overflow-hidden" style={{ animationDelay: '65ms' }}>
              <FocusTimer />
            </div>
            <div className="sc-panel flex-[5] min-h-0 flex flex-col overflow-hidden" style={{ animationDelay: '130ms' }}>
              <SystemLog />
            </div>
          </>
        ) : mode === 'outing' ? (
          /* ── 외출모드: 상태배지 + 카메라 4개(보안) + 시스템로그 ── */
          <>
            <div className="sc-panel shrink-0 bg-zinc-900 rounded-xl border border-amber-800/40 px-4 py-3 flex items-center gap-3" style={{ animationDelay: '0ms' }}>
              <span className="w-2 h-2 rounded-full bg-amber-400 animate-pulse shrink-0" />
              <div>
                <p className="text-xs font-semibold text-amber-300">외출 중</p>
                <p className="text-[11px] text-zinc-500 mt-0.5">로봇 보안 대기 모드</p>
              </div>
            </div>
            <div className="sc-panel flex-[7] min-h-0 grid grid-cols-2 grid-rows-2 gap-3" style={{ animationDelay: '65ms' }}>
              <CameraStream src="/api/vision/stream/top" label="Top View" />
              <CameraStream src="/api/vision/stream/front" label="Front (D456)" />
              <CameraStream src="/api/vision/stream/arm-left" label="Left Wrist" />
              <CameraStream src="/api/vision/stream/arm-right" label="Right Wrist" />
            </div>
            <div className="sc-panel flex-[3] min-h-0 flex flex-col overflow-hidden" style={{ animationDelay: '130ms' }}>
              <SystemLog />
            </div>
          </>
        ) : (
          /* ── 기본모드(idle): 카메라 + 텔레메트리 ── */
          <>
            <div className="sc-panel flex-[3] min-h-0 grid grid-cols-2 gap-3" style={{ animationDelay: '0ms' }}>
              <CameraStream src="/api/vision/stream/top" label="Top View" />
              <CameraStream src="/api/vision/stream/front" label="Front (D456)" />
            </div>
            <div className="sc-panel flex-[2] min-h-0 grid grid-cols-2 gap-3" style={{ animationDelay: '65ms' }}>
              <CameraStream src="/api/vision/stream/arm-left" label="Left Wrist" />
              <CameraStream src="/api/vision/stream/arm-right" label="Right Wrist" />
            </div>
            <div className="sc-panel flex-[7] min-h-0 flex flex-col overflow-hidden" style={{ animationDelay: '130ms' }}>
              <RobotTelemetry />
            </div>
          </>
        )}
      </section>
    </div>
  );
}
