// 영상 촬영용 임시 페이지 — 로봇팔만 검은 배경에 단독으로 렌더링
// URL: /cinematic
// 단축키:
//   1~4  : 컷별 조명 프리셋 (Cut1 Reveal / Cut2 Close-up / Cut3 Silhouette / Cut4 Hero)
//   SPACE: 재생/일시정지 (현재 컷의 시작→끝 키프레임을 4초간 자동 보간)
//   H    : UI(가이드/슬라이더) 토글 — 캡처 직전 H로 숨기고 촬영
//   R    : 현재 컷의 조명을 프리셋 기본값으로 리셋
//   ESC  : 대시보드로 복귀

import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Canvas, useFrame, useThree } from '@react-three/fiber';
import { OrbitControls, Environment } from '@react-three/drei';
import { OrthographicCamera, MeshStandardMaterial, Mesh, Color } from 'three';
import { RobotTwin } from '@/components/dashboard/RobotTwin';

type CutPreset = 'cut1' | 'cut2' | 'cut3' | 'cut4';

const CUT_LABEL: Record<CutPreset, string> = {
  cut1: 'Cut 1 — Slow Reveal',
  cut2: 'Cut 2 — Close-up Texture',
  cut3: 'Cut 3 — Silhouette Tease',
  cut4: 'Cut 4 — Hero Pose',
};

const CUT_DURATION = 4; // 초 — 컷당 재생 길이

// ─── 조명 모델 ─────────────────────────────────────
// 방향을 구면좌표(azimuth/elevation, deg)로 표현 — 슬라이더 직관성↑
type LightKind = 'directional' | 'spot' | 'point';

interface LightConfig {
  id: string;
  label: string;
  kind: LightKind;
  azimuthDeg: number;
  elevationDeg: number;
  radius: number;
  intensity: number;
  color: string;
  angle?: number;
  penumbra?: number;
}

interface CameraState {
  azimuthDeg: number;
  elevationDeg: number;
  distance: number;
  zoom: number;
}

interface CutSettings {
  ambient: number;
  lights: LightConfig[];
  cameraStart: CameraState; // 재생 시작 시점 카메라
  cameraEnd: CameraState;   // 재생 끝 시점 카메라
  lightsEnd: LightConfig[]; // 재생 끝 시점 조명 (lights는 시작)
}

// 구면좌표 → 데카르트 변환 (Three.js: Y-up)
function sphericalToCartesian(azDeg: number, elDeg: number, r: number): [number, number, number] {
  const az = (azDeg * Math.PI) / 180;
  const el = (elDeg * Math.PI) / 180;
  const cosEl = Math.cos(el);
  return [r * cosEl * Math.sin(az), r * Math.sin(el), r * cosEl * Math.cos(az)];
}

const lerp = (a: number, b: number, t: number) => a + (b - a) * t;
// ease-in-out cubic — 자연스러운 가감속
const easeInOut = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);

function lerpLight(a: LightConfig, b: LightConfig, t: number): LightConfig {
  return {
    ...a,
    azimuthDeg: lerp(a.azimuthDeg, b.azimuthDeg, t),
    elevationDeg: lerp(a.elevationDeg, b.elevationDeg, t),
    radius: lerp(a.radius, b.radius, t),
    intensity: lerp(a.intensity, b.intensity, t),
  };
}

function lerpCamera(a: CameraState, b: CameraState, t: number): CameraState {
  return {
    azimuthDeg: lerp(a.azimuthDeg, b.azimuthDeg, t),
    elevationDeg: lerp(a.elevationDeg, b.elevationDeg, t),
    distance: lerp(a.distance, b.distance, t),
    zoom: lerp(a.zoom, b.zoom, t),
  };
}

// ─── 컷별 프리셋 (시작 → 끝 키프레임 한 쌍) ───────────
const PRESETS: Record<CutPreset, CutSettings> = {
  // Cut1: 어둠 속 아래에서 위로 빛이 쓸어올라가며 카메라는 살짝 줌아웃
  cut1: {
    ambient: 0.04,
    lights: [
      { id: 'key',  label: 'Key (Up-Sweep)', kind: 'spot',        azimuthDeg: 0,  elevationDeg: -75, radius: 1.6, intensity: 30,  color: '#4ea0ff', angle: 0.5, penumbra: 1 },
      { id: 'fill', label: 'Fill (Front-R)', kind: 'directional', azimuthDeg: 35, elevationDeg: 25,  radius: 1.1, intensity: 0.15, color: '#7fb3ff' },
    ],
    lightsEnd: [
      { id: 'key',  label: 'Key (Up-Sweep)', kind: 'spot',        azimuthDeg: 0,  elevationDeg: 30,  radius: 1.6, intensity: 80,  color: '#4ea0ff', angle: 0.5, penumbra: 1 },
      { id: 'fill', label: 'Fill (Front-R)', kind: 'directional', azimuthDeg: 35, elevationDeg: 25,  radius: 1.1, intensity: 0.6,  color: '#7fb3ff' },
    ],
    cameraStart: { azimuthDeg: 0,   elevationDeg: 8,  distance: 1.6, zoom: 850 },
    cameraEnd:   { azimuthDeg: 12,  elevationDeg: 14, distance: 1.6, zoom: 700 },
  },

  // Cut2: 측면에서 림라이트가 회전하며 카메라도 같이 패닝 — 재질감 드러내기
  cut2: {
    ambient: 0.18,
    lights: [
      { id: 'rim_l',  label: 'Rim (Left)',   kind: 'directional', azimuthDeg: -85, elevationDeg: 12, radius: 1.4, intensity: 1.8,  color: '#9cc7ff' },
      { id: 'fill_r', label: 'Fill (Right)', kind: 'directional', azimuthDeg: 90,  elevationDeg: 10, radius: 1.3, intensity: 0.6,  color: '#ffffff' },
      { id: 'glow',   label: 'Glow (Front)', kind: 'point',       azimuthDeg: 0,   elevationDeg: 25, radius: 0.85, intensity: 0.5, color: '#4ea0ff' },
    ],
    lightsEnd: [
      { id: 'rim_l',  label: 'Rim (Left)',   kind: 'directional', azimuthDeg: -40, elevationDeg: 25, radius: 1.4, intensity: 2.3,  color: '#9cc7ff' },
      { id: 'fill_r', label: 'Fill (Right)', kind: 'directional', azimuthDeg: 130, elevationDeg: 5,  radius: 1.3, intensity: 1.0,  color: '#ffffff' },
      { id: 'glow',   label: 'Glow (Front)', kind: 'point',       azimuthDeg: 0,   elevationDeg: 20, radius: 0.7,  intensity: 0.8, color: '#4ea0ff' },
    ],
    cameraStart: { azimuthDeg: -35, elevationDeg: 5,  distance: 1.1, zoom: 1400 },
    cameraEnd:   { azimuthDeg: 25,  elevationDeg: 12, distance: 1.1, zoom: 1400 },
  },

  // Cut3: 백라이트가 천천히 강해지며 카메라는 줌아웃 — 실루엣이 점점 드러남
  cut3: {
    ambient: 0.04,
    lights: [
      { id: 'back_c', label: 'Back (Center)', kind: 'directional', azimuthDeg: 180,  elevationDeg: 22, radius: 1.6, intensity: 2.0, color: '#3a8eff' },
      { id: 'back_l', label: 'Back (Left)',   kind: 'directional', azimuthDeg: -150, elevationDeg: 10, radius: 1.45,intensity: 0.6, color: '#1f5bff' },
    ],
    lightsEnd: [
      { id: 'back_c', label: 'Back (Center)', kind: 'directional', azimuthDeg: 180,  elevationDeg: 28, radius: 1.6, intensity: 6.0, color: '#3a8eff' },
      { id: 'back_l', label: 'Back (Left)',   kind: 'directional', azimuthDeg: -150, elevationDeg: 14, radius: 1.45,intensity: 2.2, color: '#1f5bff' },
    ],
    cameraStart: { azimuthDeg: 0, elevationDeg: 10, distance: 1.2, zoom: 1100 },
    cameraEnd:   { azimuthDeg: 0, elevationDeg: 14, distance: 1.6, zoom: 600 },
  },

  // Cut4: 어둠에서 스튜디오 풀라이트로 페이드인, 카메라는 정면 고정 줌인
  cut4: {
    ambient: 0.05,
    lights: [
      { id: 'key',    label: 'Key (Top)',    kind: 'directional', azimuthDeg: 0,    elevationDeg: 50, radius: 2.0, intensity: 0.15, color: '#dce8ff' },
      { id: 'fill_l', label: 'Fill (Left)',  kind: 'directional', azimuthDeg: -55,  elevationDeg: 35, radius: 1.8, intensity: 0.1,  color: '#a8c4ff' },
      { id: 'fill_r', label: 'Fill (Right)', kind: 'directional', azimuthDeg: 65,   elevationDeg: 38, radius: 1.7, intensity: 0.1,  color: '#fff5e6' },
      { id: 'back',   label: 'Back (Cool)',  kind: 'directional', azimuthDeg: 180,  elevationDeg: 25, radius: 2.0, intensity: 1.2,  color: '#6c9bff' },
    ],
    lightsEnd: [
      { id: 'key',    label: 'Key (Top)',    kind: 'directional', azimuthDeg: 0,    elevationDeg: 45, radius: 2.0, intensity: 1.4,  color: '#dce8ff' },
      { id: 'fill_l', label: 'Fill (Left)',  kind: 'directional', azimuthDeg: -55,  elevationDeg: 35, radius: 1.8, intensity: 0.9,  color: '#a8c4ff' },
      { id: 'fill_r', label: 'Fill (Right)', kind: 'directional', azimuthDeg: 65,   elevationDeg: 38, radius: 1.7, intensity: 0.7,  color: '#fff5e6' },
      { id: 'back',   label: 'Back (Cool)',  kind: 'directional', azimuthDeg: 180,  elevationDeg: 25, radius: 2.0, intensity: 0.65, color: '#6c9bff' },
    ],
    cameraStart: { azimuthDeg: 0, elevationDeg: 10, distance: 1.5, zoom: 600 },
    cameraEnd:   { azimuthDeg: 0, elevationDeg: 10, distance: 1.3, zoom: 800 },
  },
};

function clonePresets(): Record<CutPreset, CutSettings> {
  return JSON.parse(JSON.stringify(PRESETS));
}

export default function CinematicPage() {
  const navigate = useNavigate();
  const [cut, setCut] = useState<CutPreset>('cut1');
  const [uiVisible, setUiVisible] = useState(true);
  const [settings, setSettings] = useState<Record<CutPreset, CutSettings>>(() => clonePresets());

  // 재생 상태
  const [playing, setPlaying] = useState(false);
  const [progress, setProgress] = useState(0); // 0~1 (현재 컷 내부 진행률)

  // 메탈릭 재질 컨트롤 (시네마틱 페이지에서만 로봇 표면을 오버라이드)
  const [metalEnabled, setMetalEnabled] = useState(true);
  const [metalness, setMetalness] = useState(0.95);
  const [roughness, setRoughness] = useState(0.25);
  const [envIntensity, setEnvIntensity] = useState(0.6);
  const [tint, setTint] = useState('#cfd6df'); // 살짝 차가운 메탈 톤

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA') return;

      if (e.code === 'Space') {
        e.preventDefault();
        setPlaying((p) => !p);
      } else if (e.key === '1') { setCut('cut1'); setProgress(0); setPlaying(false); }
      else if (e.key === '2') { setCut('cut2'); setProgress(0); setPlaying(false); }
      else if (e.key === '3') { setCut('cut3'); setProgress(0); setPlaying(false); }
      else if (e.key === '4') { setCut('cut4'); setProgress(0); setPlaying(false); }
      else if (e.key.toLowerCase() === 'h') setUiVisible((v) => !v);
      else if (e.key.toLowerCase() === 'r') {
        setSettings((prev) => ({ ...prev, [cut]: JSON.parse(JSON.stringify(PRESETS[cut])) }));
        setProgress(0);
        setPlaying(false);
      } else if (e.key === 'Escape') navigate('/');
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [navigate, cut]);

  // 재생 루프 — requestAnimationFrame
  useEffect(() => {
    if (!playing) return;
    let raf = 0;
    let last = performance.now();
    const tick = (now: number) => {
      const dt = (now - last) / 1000;
      last = now;
      setProgress((p) => {
        const next = p + dt / CUT_DURATION;
        if (next >= 1) {
          setPlaying(false);
          return 1;
        }
        return next;
      });
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [playing]);

  const current = settings[cut];

  // 현재 보간된 조명/카메라 상태 (재생 중이거나 progress>0이면 보간, 아니면 시작 상태)
  const t = easeInOut(progress);
  const interpolatedLights = useMemo(
    () => current.lights.map((l, i) => {
      const end = current.lightsEnd[i];
      return end ? lerpLight(l, end, t) : l;
    }),
    [current.lights, current.lightsEnd, t],
  );
  const interpolatedCamera = useMemo(
    () => lerpCamera(current.cameraStart, current.cameraEnd, t),
    [current.cameraStart, current.cameraEnd, t],
  );

  const updateLight = (idx: number, patch: Partial<LightConfig>, which: 'start' | 'end') => {
    setSettings((prev) => {
      const next = { ...prev };
      const key = which === 'start' ? 'lights' : 'lightsEnd';
      const cutCopy = { ...next[cut], [key]: next[cut][key].map((l, i) => (i === idx ? { ...l, ...patch } : l)) };
      next[cut] = cutCopy;
      return next;
    });
  };

  const updateAmbient = (v: number) => {
    setSettings((prev) => ({ ...prev, [cut]: { ...prev[cut], ambient: v } }));
  };

  return (
    <div className="fixed inset-0 w-screen h-screen bg-black overflow-hidden cursor-none">
      <Canvas
        orthographic
        camera={{ position: [0, 0.25, 1.4], zoom: 700 }}
        dpr={[1, 2]}
        gl={{ antialias: true, powerPreference: 'high-performance' }}
      >
        <color attach="background" args={['#000000']} />

        <ambientLight intensity={current.ambient} />
        {interpolatedLights.map((l) => {
          const pos = sphericalToCartesian(l.azimuthDeg, l.elevationDeg, l.radius);
          if (l.kind === 'spot') {
            return <spotLight key={l.id} position={pos} angle={l.angle ?? 0.5} penumbra={l.penumbra ?? 1} intensity={l.intensity} color={l.color} />;
          }
          if (l.kind === 'point') {
            return <pointLight key={l.id} position={pos} intensity={l.intensity} color={l.color} />;
          }
          return <directionalLight key={l.id} position={pos} intensity={l.intensity} color={l.color} />;
        })}

        {metalEnabled && <Environment preset="studio" background={false} environmentIntensity={envIntensity} />}

        <group>
          <RobotTwin side="left" position={[0, -0.25, 0]} rotation={[0, 0, 0]} />
          {metalEnabled && <MetallicOverlay metalness={metalness} roughness={roughness} tint={tint} />}
        </group>

        <CameraRig state={interpolatedCamera} userControl={!playing && progress === 0} />
      </Canvas>

      {/* UI 전체 토글 버튼 — 항상 우하단에 표시, 패널 위에서만 커서 보임 */}
      <button
        onClick={() => setUiVisible((v) => !v)}
        className="absolute bottom-5 right-5 cursor-auto w-8 h-8 rounded-full bg-zinc-900/80 hover:bg-zinc-800 border border-zinc-700/60 text-zinc-400 hover:text-zinc-200 flex items-center justify-center backdrop-blur-sm transition-colors shadow-lg text-xs"
        title="UI 토글 (H)"
      >
        {uiVisible ? '×' : '⊹'}
      </button>

      {uiVisible && (
        <>
          {/* 좌상단: 컷 라벨 */}
          <div className="absolute top-5 left-5 flex flex-col gap-1 pointer-events-none select-none cursor-none">
            <span className="text-[11px] tracking-[0.3em] uppercase text-zinc-500">cinematic capture</span>
            <span className="text-sm text-zinc-200 font-semibold">{CUT_LABEL[cut]}</span>
          </div>

          {/* 우상단: 컷 전환 버튼 */}
          <div className="absolute top-5 right-5 flex gap-1.5 cursor-auto">
            {(['cut1', 'cut2', 'cut3', 'cut4'] as CutPreset[]).map((c, i) => (
              <button
                key={c}
                onClick={() => { setCut(c); setProgress(0); setPlaying(false); }}
                className={`text-xs px-3 py-1.5 rounded-full border transition-colors ${
                  cut === c
                    ? 'bg-zinc-50 text-zinc-950 border-zinc-50'
                    : 'bg-zinc-900/60 text-zinc-400 border-zinc-700 hover:text-zinc-200 hover:border-zinc-500'
                }`}
              >
                {i + 1}
              </button>
            ))}
          </div>

          {/* 하단 중앙: 재생 컨트롤 */}
          <div className="absolute bottom-6 left-1/2 -translate-x-1/2 cursor-auto">
            <PlaybackBar
              playing={playing}
              progress={progress}
              onTogglePlay={() => {
                if (progress >= 1) setProgress(0);
                setPlaying((p) => !p);
              }}
              onSeek={(v) => { setPlaying(false); setProgress(v); }}
              onReset={() => { setPlaying(false); setProgress(0); }}
            />
          </div>

          {/* 우측: 조명 컨트롤 패널 */}
          <div className="absolute top-20 right-5 cursor-auto">
            <LightingPanel
              settings={current}
              onChangeAmbient={updateAmbient}
              onChangeLight={updateLight}
              onResetPreset={() => { setSettings((prev) => ({ ...prev, [cut]: JSON.parse(JSON.stringify(PRESETS[cut])) })); setProgress(0); setPlaying(false); }}
            />
          </div>

          {/* 좌측 하단: 메탈 재질 컨트롤 */}
          <div className="absolute bottom-20 left-5 cursor-auto">
            <MaterialPanel
              enabled={metalEnabled}
              metalness={metalness}
              roughness={roughness}
              envIntensity={envIntensity}
              tint={tint}
              onToggle={setMetalEnabled}
              onMetalness={setMetalness}
              onRoughness={setRoughness}
              onEnvIntensity={setEnvIntensity}
              onTint={setTint}
            />
          </div>

          {/* 최하단: 단축키 가이드 */}
          <div className="absolute bottom-1 left-1/2 -translate-x-1/2 text-[10px] text-zinc-600 font-mono tracking-wider select-none pointer-events-none">
            1~4 cuts · SPACE play · H hide · R reset · ESC back
          </div>
        </>
      )}
    </div>
  );
}

// ─── 메탈릭 오버레이: scene을 순회하며 모든 mesh material을 metallic으로 교체 ───
// 원본 material을 ref에 저장해두고 언마운트 시 복원 — 다른 페이지에 영향 없음.
function MetallicOverlay({ metalness, roughness, tint }: { metalness: number; roughness: number; tint: string }) {
  const { scene } = useThree();
  const overridesRef = useMemo(() => new Map<Mesh, { original: any; replacement: MeshStandardMaterial }>(), []);
  const tintColor = useMemo(() => new Color(tint), [tint]);

  useEffect(() => {
    // 매 렌더마다 새로 발견된 mesh가 있으면 material을 메탈릭 버전으로 교체
    const interval = setInterval(() => {
      scene.traverse((node) => {
        if (!(node instanceof Mesh)) return;
        if (overridesRef.has(node)) return;
        const original = node.material;
        const replacement = new MeshStandardMaterial({
          color: tintColor,
          metalness,
          roughness,
        });
        overridesRef.set(node, { original, replacement });
        node.material = replacement;
      });
    }, 100);
    return () => clearInterval(interval);
  }, [scene, overridesRef, tintColor, metalness, roughness]);

  // 슬라이더 값 변경 시 기존 replacement들도 즉시 업데이트
  useEffect(() => {
    overridesRef.forEach(({ replacement }) => {
      replacement.metalness = metalness;
      replacement.roughness = roughness;
      replacement.color.set(tintColor);
      replacement.needsUpdate = true;
    });
  }, [metalness, roughness, tintColor, overridesRef]);

  // 언마운트 시 원본 material 복원
  useEffect(() => {
    return () => {
      overridesRef.forEach(({ original, replacement }, mesh) => {
        mesh.material = original;
        replacement.dispose();
      });
      overridesRef.clear();
    };
  }, [overridesRef]);

  return null;
}

// ─── 카메라 리그: 보간 중에는 자동으로 위치 갱신, 정지 상태에선 OrbitControls 활성화 ───
function CameraRig({ state, userControl }: { state: CameraState; userControl: boolean }) {
  const { camera } = useThree();
  // userControl=false 일 때만 매 프레임 카메라를 강제로 키프레임 위치로 옮김
  useFrame(() => {
    if (userControl) return;
    const pos = sphericalToCartesian(state.azimuthDeg, state.elevationDeg, state.distance);
    camera.position.set(pos[0], pos[1], pos[2]);
    camera.lookAt(0, 0, 0);
    if (camera instanceof OrthographicCamera) {
      camera.zoom = state.zoom;
      camera.updateProjectionMatrix();
    }
  });

  return (
    <OrbitControls
      makeDefault
      target={[0, 0, 0]}
      enableDamping
      dampingFactor={0.08}
      minDistance={0.4}
      maxDistance={4}
      enabled={userControl}
    />
  );
}

// ─── 재생 컨트롤 바 ─────────────────────────────────
function PlaybackBar({
  playing, progress, onTogglePlay, onSeek, onReset,
}: {
  playing: boolean; progress: number;
  onTogglePlay: () => void; onSeek: (v: number) => void; onReset: () => void;
}) {
  return (
    <div className="flex items-center gap-3 bg-zinc-900/85 backdrop-blur-md border border-zinc-700/60 rounded-full px-4 py-2 shadow-2xl">
      <button
        onClick={onTogglePlay}
        className="w-9 h-9 rounded-full bg-zinc-50 hover:bg-white text-zinc-950 flex items-center justify-center transition-colors"
        aria-label={playing ? 'Pause' : 'Play'}
      >
        {playing ? (
          <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="5" width="4" height="14" rx="1" /><rect x="14" y="5" width="4" height="14" rx="1" /></svg>
        ) : (
          <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><path d="M8 5v14l11-7z" /></svg>
        )}
      </button>
      <input
        type="range"
        min={0}
        max={1}
        step={0.001}
        value={progress}
        onChange={(e) => onSeek(parseFloat(e.target.value))}
        className="w-[280px] h-1 accent-zinc-200 cursor-pointer"
      />
      <span className="text-[11px] font-mono text-zinc-400 tabular-nums w-16 text-right">
        {(progress * CUT_DURATION).toFixed(1)}s / {CUT_DURATION.toFixed(1)}s
      </span>
      <button
        onClick={onReset}
        className="text-[10px] px-2 py-0.5 rounded-full bg-zinc-800 hover:bg-zinc-700 text-zinc-400 hover:text-zinc-200 border border-zinc-700 transition-colors"
      >
        ↺
      </button>
    </div>
  );
}

// ─── 메탈 재질 패널 ─────────────────────────────────
interface MaterialPanelProps {
  enabled: boolean;
  metalness: number;
  roughness: number;
  envIntensity: number;
  tint: string;
  onToggle: (v: boolean) => void;
  onMetalness: (v: number) => void;
  onRoughness: (v: number) => void;
  onEnvIntensity: (v: number) => void;
  onTint: (v: string) => void;
}

function MaterialPanel({
  enabled, metalness, roughness, envIntensity, tint,
  onToggle, onMetalness, onRoughness, onEnvIntensity, onTint,
}: MaterialPanelProps) {
  return (
    <div className="w-[260px] bg-zinc-900/85 backdrop-blur-md border border-zinc-700/60 rounded-xl p-4 text-zinc-200 shadow-2xl">
      <div className="flex items-center justify-between mb-3">
        <span className="text-[11px] tracking-[0.25em] uppercase text-zinc-400">Material</span>
        <button
          onClick={() => onToggle(!enabled)}
          className={`text-[10px] px-2 py-0.5 rounded-full border transition-colors ${
            enabled
              ? 'bg-zinc-50 text-zinc-950 border-zinc-50'
              : 'bg-zinc-800 text-zinc-400 border-zinc-700 hover:text-zinc-200'
          }`}
        >
          {enabled ? 'metallic ON' : 'metallic OFF'}
        </button>
      </div>

      <div className={enabled ? '' : 'opacity-40 pointer-events-none'}>
        <Slider label="Metalness"    value={metalness}    min={0} max={1}    step={0.01} onChange={onMetalness} />
        <Slider label="Roughness"    value={roughness}    min={0} max={1}    step={0.01} onChange={onRoughness} />
        <Slider label="Env Intensity" value={envIntensity} min={0} max={2}    step={0.05} onChange={onEnvIntensity} />
        <div className="flex items-center justify-between mt-2">
          <span className="text-[10px] text-zinc-500">Tint</span>
          <input
            type="color"
            value={tint}
            onChange={(e) => onTint(e.target.value)}
            className="w-7 h-5 bg-transparent border border-zinc-700 rounded cursor-pointer"
          />
        </div>
      </div>
    </div>
  );
}

// ─── 슬라이더 패널 (Start/End 키프레임을 탭으로 전환) ──────────
interface PanelProps {
  settings: CutSettings;
  onChangeAmbient: (v: number) => void;
  onChangeLight: (idx: number, patch: Partial<LightConfig>, which: 'start' | 'end') => void;
  onResetPreset: () => void;
}

function LightingPanel({ settings, onChangeAmbient, onChangeLight, onResetPreset }: PanelProps) {
  const [tab, setTab] = useState<'start' | 'end'>('start');
  const lights = tab === 'start' ? settings.lights : settings.lightsEnd;

  return (
    <div className="w-[320px] max-h-[calc(100vh-12rem)] overflow-y-auto bg-zinc-900/85 backdrop-blur-md border border-zinc-700/60 rounded-xl p-4 text-zinc-200 shadow-2xl">
      <div className="flex items-center justify-between mb-3">
        <span className="text-[11px] tracking-[0.25em] uppercase text-zinc-400">Lighting</span>
        <button
          onClick={onResetPreset}
          className="text-[10px] px-2 py-0.5 rounded-full bg-zinc-800 hover:bg-zinc-700 text-zinc-400 hover:text-zinc-200 border border-zinc-700 transition-colors"
        >
          reset
        </button>
      </div>

      {/* Start / End 키프레임 탭 */}
      <div className="flex gap-1 mb-3 p-0.5 bg-zinc-950/60 rounded-lg border border-zinc-800">
        {(['start', 'end'] as const).map((k) => (
          <button
            key={k}
            onClick={() => setTab(k)}
            className={`flex-1 text-[11px] py-1 rounded-md transition-colors ${
              tab === k ? 'bg-zinc-700 text-zinc-50' : 'text-zinc-500 hover:text-zinc-300'
            }`}
          >
            {k === 'start' ? '◐ Start' : 'End ◑'}
          </button>
        ))}
      </div>

      <Slider label="Ambient" value={settings.ambient} min={0} max={1} step={0.01} onChange={onChangeAmbient} />

      <div className="h-px bg-zinc-800 my-3" />

      {lights.map((l, idx) => (
        <LightRow key={`${tab}-${l.id}`} light={l} onChange={(patch) => onChangeLight(idx, patch, tab)} />
      ))}
    </div>
  );
}

function LightRow({ light, onChange }: { light: LightConfig; onChange: (patch: Partial<LightConfig>) => void }) {
  const intensityMax = light.kind === 'spot' ? 200 : 8;
  const intensityStep = light.kind === 'spot' ? 1 : 0.05;

  const colorDot = useMemo(
    () => <span className="inline-block w-2.5 h-2.5 rounded-full border border-zinc-600" style={{ backgroundColor: light.color }} />,
    [light.color],
  );

  return (
    <div className="mb-4 last:mb-0">
      <div className="flex items-center gap-2 mb-1.5">
        {colorDot}
        <span className="text-xs font-semibold text-zinc-100">{light.label}</span>
        <span className="text-[10px] text-zinc-500 uppercase tracking-wider">{light.kind}</span>
      </div>
      <Slider label="Azimuth"   value={light.azimuthDeg}   min={-180} max={180} step={1}    unit="°" onChange={(v) => onChange({ azimuthDeg: v })} />
      <Slider label="Elevation" value={light.elevationDeg} min={-90}  max={90}  step={1}    unit="°" onChange={(v) => onChange({ elevationDeg: v })} />
      <Slider label="Distance"  value={light.radius}       min={0.3}  max={3}   step={0.05}          onChange={(v) => onChange({ radius: v })} />
      <Slider label="Intensity" value={light.intensity}    min={0}    max={intensityMax} step={intensityStep} onChange={(v) => onChange({ intensity: v })} />
      <div className="flex items-center justify-between mt-1.5">
        <span className="text-[10px] text-zinc-500">Color</span>
        <input
          type="color"
          value={light.color}
          onChange={(e) => onChange({ color: e.target.value })}
          className="w-7 h-5 bg-transparent border border-zinc-700 rounded cursor-pointer"
        />
      </div>
    </div>
  );
}

function Slider({
  label, value, min, max, step, unit = '', onChange,
}: {
  label: string; value: number; min: number; max: number; step: number; unit?: string;
  onChange: (v: number) => void;
}) {
  return (
    <div className="mb-1.5">
      <div className="flex items-center justify-between text-[10px] text-zinc-400 mb-0.5">
        <span>{label}</span>
        <span className="font-mono text-zinc-300">{Number.isInteger(step) ? value.toFixed(0) : value.toFixed(2)}{unit}</span>
      </div>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(e) => onChange(parseFloat(e.target.value))}
        className="w-full h-1 accent-zinc-200 cursor-pointer"
      />
    </div>
  );
}
