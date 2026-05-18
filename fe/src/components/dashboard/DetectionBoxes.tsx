import { useRef, useEffect, useState } from 'react';
import { useFrame } from '@react-three/fiber';
import { Text } from '@react-three/drei';
import * as THREE from 'three';
import { usePerceptionStore } from '@/stores/usePerceptionStore';
import type { Detection } from '@/types/robot';

const LERP   = 0.15;
const TTL_MS = 2000;  // YOLO 일시 드롭에도 박스 유지 (5Hz 기준 10프레임 버퍼)
const FOOTPRINT_FALLBACK = 0.06;  // bbox 없을 때 박스 가로/세로 기본 6cm
const FOOTPRINT_MIN = 0.02;
const FOOTPRINT_MAX = 0.4;

// D456 top-down 카메라 시야 추정 (cam_h≈55cm 기준)
const CAM_VIEW_W = 0.8;  // 가로 시야 약 80cm
const CAM_VIEW_D = 0.5;  // 세로 시야 약 50cm
const CAM_FRAME_W = 640;
const CAM_FRAME_H = 480;

// size3d 없을 때 YOLO 클래스명으로 통상적 높이 추정 (단위: m)
// 책상 위에 흔히 놓이는 COCO 클래스 위주.
const TYPICAL_HEIGHTS: Record<string, number> = {
  keyboard:    0.025,
  mouse:       0.04,
  laptop:      0.03,
  book:        0.04,
  cup:         0.10,
  'wine glass': 0.18,
  bottle:      0.22,
  'cell phone': 0.01,
  remote:      0.02,
  scissors:    0.02,
  banana:      0.04,
  apple:       0.08,
  orange:      0.08,
  clock:       0.04,
  vase:        0.20,
  'teddy bear':0.20,
};

// 라벨별 박스 색상 — 자주 등장 클래스 명시, 그 외는 hash 기반 자동 배정
const LABEL_COLORS: Record<string, string> = {
  keyboard:     '#22d3ee',  // cyan
  mouse:        '#a3e635',  // lime
  laptop:       '#60a5fa',  // blue
  book:         '#fbbf24',  // amber
  cup:          '#f472b6',  // pink
  'wine glass': '#c084fc',  // purple
  bottle:       '#34d399',  // emerald
  'cell phone': '#fb7185',  // rose
  remote:       '#94a3b8',  // slate
  scissors:     '#facc15',  // yellow
  person:       '#f97316',  // orange
};

const HASH_PALETTE = [
  '#22d3ee', '#a3e635', '#60a5fa', '#fbbf24', '#f472b6',
  '#c084fc', '#34d399', '#fb7185', '#facc15', '#06b6d4',
];

function colorForLabel(name: string): string {
  if (LABEL_COLORS[name]) return LABEL_COLORS[name];
  // 같은 라벨은 항상 같은 색 — 문자열 해시
  let hash = 0;
  for (let i = 0; i < name.length; i++) hash = (hash * 31 + name.charCodeAt(i)) | 0;
  return HASH_PALETTE[Math.abs(hash) % HASH_PALETTE.length];
}

function calcH(det: Detection) {
  if (det.size3d?.h) return Math.min(Math.max(det.size3d.h, 0.02), 0.3);
  const guess = TYPICAL_HEIGHTS[det.name] ?? 0.08;
  return Math.min(Math.max(guess, 0.02), 0.3);
}

/** bbox 픽셀 크기 → desk 평면 미터로 환산한 박스 footprint (w, d). */
function calcFootprint(det: Detection): { w: number; d: number } {
  if (!det.bbox) return { w: FOOTPRINT_FALLBACK, d: FOOTPRINT_FALLBACK };
  const [x1, y1, x2, y2] = det.bbox;
  const w = ((x2 - x1) / CAM_FRAME_W) * CAM_VIEW_W;
  const d = ((y2 - y1) / CAM_FRAME_H) * CAM_VIEW_D;
  return {
    w: Math.min(Math.max(w, FOOTPRINT_MIN), FOOTPRINT_MAX),
    d: Math.min(Math.max(d, FOOTPRINT_MIN), FOOTPRINT_MAX),
  };
}

/** 카메라 평면 좌표 → world XZ 좌표. 카메라 마운트가 scene 축과 180° 회전. */
function camToWorld(camX: number, camY: number): { x: number; y: number } {
  return { x: -camX, y: -camY };
}

/**
 * Detection 의 위치 — position3d 우선, 없으면 bbox 픽셀로 카메라 평면 좌표 계산.
 * 두 경로 모두 camToWorld 로 일관되게 변환됨.
 */
function getPos(det: Detection): { x: number; y: number } | null {
  if (det.position3d) return camToWorld(det.position3d.x, det.position3d.y);
  if (!det.bbox) return null;
  const [x1, y1, x2, y2] = det.bbox;
  const camX = ((x1 + x2) / 2 / CAM_FRAME_W - 0.5) * CAM_VIEW_W;
  const camY = ((y1 + y2) / 2 / CAM_FRAME_H - 0.5) * CAM_VIEW_D;
  return camToWorld(camX, camY);
}

interface TrackedEntry {
  det: Detection;
  lastSeenAt: number;
}

// TrackedBox는 mapRef에서 직접 읽어 React prop 의존성 최소화
function TrackedBox({ id, mapRef, isSelected, onSelect }: {
  id: string;
  mapRef: React.RefObject<Map<string, TrackedEntry>>;
  isSelected: boolean;
  onSelect: () => void;
}) {
  const groupRef = useRef<THREE.Group>(null);
  const fillRef  = useRef<THREE.Mesh>(null);
  const wireRef  = useRef<THREE.Mesh>(null);
  const textRef  = useRef<THREE.Object3D>(null);
  // 크기 lerp용 — bbox 흔들림으로 박스가 떨리는 현상 완화
  const smoothSize = useRef<[number, number, number]>([0.06, 0.06, 0.06]);

  // 마운트 시 초기 위치/크기 세팅
  useEffect(() => {
    const entry = mapRef.current.get(id);
    if (!entry || !groupRef.current) return;
    const pos = getPos(entry.det);
    if (!pos) return;
    const h = calcH(entry.det);
    const { w, d } = calcFootprint(entry.det);
    groupRef.current.position.set(pos.x, h / 2 + 0.002, pos.y);
    smoothSize.current = [w, h, d];
    fillRef.current?.scale.set(w, h, d);
    wireRef.current?.scale.set(w, h, d);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 매 프레임: 위치 + 크기 모두 lerp (React 리렌더 불필요)
  useFrame(() => {
    if (!groupRef.current) return;
    const entry = mapRef.current.get(id);
    if (!entry) return;
    const pos = getPos(entry.det);
    if (!pos) return;
    const targetH = calcH(entry.det);
    const { w: targetW, d: targetD } = calcFootprint(entry.det);

    const [sw, sh, sd] = smoothSize.current;
    const nextW = THREE.MathUtils.lerp(sw, targetW, LERP);
    const nextH = THREE.MathUtils.lerp(sh, targetH, LERP);
    const nextD = THREE.MathUtils.lerp(sd, targetD, LERP);
    smoothSize.current = [nextW, nextH, nextD];

    const g = groupRef.current;
    g.position.x = THREE.MathUtils.lerp(g.position.x, pos.x, LERP);
    g.position.z = THREE.MathUtils.lerp(g.position.z, pos.y, LERP);
    g.position.y = nextH / 2 + 0.002;

    fillRef.current?.scale.set(nextW, nextH, nextD);
    // 와이어프레임은 fill 보다 0.2% 크게 — z-fighting 깜빡임 방지
    wireRef.current?.scale.set(nextW * 1.002, nextH * 1.002, nextD * 1.002);
    if (textRef.current) textRef.current.position.y = nextH / 2 + 0.015;
  });

  const entry = mapRef.current.get(id);
  if (!entry) return null;
  const det   = entry.det;
  const pos   = getPos(det);
  if (!pos) return null;
  const isFallback = !det.position3d;
  // 우선순위: 선택 > 이탈 > 라벨별 색상
  const color = isSelected
    ? '#a78bfa'
    : det.isDisplaced
      ? '#f97316'
      : colorForLabel(det.name);

  // 초기 렌더 시 JSX 단계에서부터 올바른 위치/크기 적용 — 1m unit cube 깜빡임 방지
  const initH = calcH(det);
  const { w: initW, d: initD } = calcFootprint(det);

  return (
    <group ref={groupRef} position={[pos.x, initH / 2 + 0.002, pos.y]}>
      {/* 박스 크기는 mesh.scale 로 동적 lerp — geometry 는 unit cube 고정 */}
      <mesh
        ref={fillRef}
        scale={[initW, initH, initD]}
        onClick={(e) => { e.stopPropagation(); onSelect(); }}
        onPointerOver={() => { document.body.style.cursor = 'pointer'; }}
        onPointerOut={() => { document.body.style.cursor = ''; }}
      >
        <boxGeometry args={[1, 1, 1]} />
        <meshStandardMaterial
          color={color}
          transparent
          opacity={isSelected ? 0.35 : 0.15}
          depthWrite={false}
        />
      </mesh>
      <mesh ref={wireRef} scale={[initW * 1.002, initH * 1.002, initD * 1.002]}>
        <boxGeometry args={[1, 1, 1]} />
        <meshStandardMaterial color={color} wireframe />
      </mesh>
      <Text
        ref={textRef as React.Ref<THREE.Mesh>}
        position={[0, initH / 2 + 0.015, 0]}
        fontSize={0.025}
        color={color}
        anchorX="center"
        anchorY="bottom"
        depthOffset={-1}
      >
        {det.name} {Math.round(det.confidence * 100)}%{isFallback ? ' ⚠' : ''}
      </Text>
    </group>
  );
}

export function DetectionBoxes() {
  const selectedDetection = usePerceptionStore((s) => s.selectedDetection);
  const setSelected       = usePerceptionStore((s) => s.setSelectedDetection);

  const mapRef            = useRef<Map<string, TrackedEntry>>(new Map());
  const [ids, setIds]     = useState<Set<string>>(new Set());

  // detections를 imperative하게 구독 — 새 ID 생길 때만 React re-render
  useEffect(() => {
    return usePerceptionStore.subscribe((state, prev) => {
      if (state.detections === prev.detections) return;
      const now = Date.now();
      let hasNew = false;
      for (const det of state.detections) {
        if (!mapRef.current.has(det.objectId)) hasNew = true;
        mapRef.current.set(det.objectId, { det, lastSeenAt: now });
      }
      if (hasNew) setIds(new Set(mapRef.current.keys()));
    });
  }, []);

  // TTL 만료 체크 — 만료된 ID 있을 때만 re-render
  // 선택된 detection 도 사라졌으면 selectedDetection 자동 클리어 (popup 누수 방지)
  useFrame(() => {
    const now = Date.now();
    let changed = false;
    for (const [id, entry] of mapRef.current) {
      if (now - entry.lastSeenAt > TTL_MS) {
        mapRef.current.delete(id);
        changed = true;
      }
    }
    if (changed) {
      document.body.style.cursor = '';
      setIds(new Set(mapRef.current.keys()));
      const sel = selectedDetection;
      if (sel && !mapRef.current.has(sel.objectId)) {
        setSelected(null);
      }
    }
  });

  return (
    <>
      {[...ids].map((id) => {
        const det = mapRef.current.get(id)?.det;
        if (!det) return null;
        return (
          <TrackedBox
            key={id}
            id={id}
            mapRef={mapRef}
            isSelected={selectedDetection?.objectId === id}
            onSelect={() => setSelected(selectedDetection?.objectId === id ? null : det)}
          />
        );
      })}
    </>
  );
}
