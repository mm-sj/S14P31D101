import { useRef, useEffect, useState } from 'react';
import { useFrame } from '@react-three/fiber';
import { Text } from '@react-three/drei';
import * as THREE from 'three';
import { usePerceptionStore } from '@/stores/usePerceptionStore';
import type { Detection } from '@/types/robot';

const BOX_W  = 0.06;
const BOX_D  = 0.06;
const LERP   = 0.15;
const TTL_MS = 800;

function calcH(det: Detection) {
  return det.size3d?.h ? Math.min(Math.max(det.size3d.h, 0.02), 0.3) : 0.08;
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

  // 마운트 시 초기 위치 세팅
  useEffect(() => {
    const entry = mapRef.current.get(id);
    if (groupRef.current && entry?.det.position3d) {
      const h = calcH(entry.det);
      groupRef.current.position.set(entry.det.position3d.x, h / 2 + 0.002, entry.det.position3d.y);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 매 프레임: mapRef에서 최신 위치 읽어 lerp (React 리렌더 불필요)
  useFrame(() => {
    if (!groupRef.current) return;
    const entry = mapRef.current.get(id);
    if (!entry?.det.position3d) return;
    const h = calcH(entry.det);
    const g = groupRef.current;
    g.position.x = THREE.MathUtils.lerp(g.position.x, entry.det.position3d.x, LERP);
    g.position.z = THREE.MathUtils.lerp(g.position.z, entry.det.position3d.y, LERP);
    g.position.y = h / 2 + 0.002;
  });

  const entry = mapRef.current.get(id);
  if (!entry?.det.position3d) return null;
  const det   = entry.det;
  const h     = calcH(det);
  const color = isSelected ? '#a78bfa' : det.isDisplaced ? '#f97316' : '#22d3ee';

  return (
    <group ref={groupRef}>
      <mesh
        onClick={(e) => { e.stopPropagation(); onSelect(); }}
        onPointerOver={() => { document.body.style.cursor = 'pointer'; }}
        onPointerOut={() => { document.body.style.cursor = ''; }}
      >
        <boxGeometry args={[BOX_W, h, BOX_D]} />
        <meshStandardMaterial
          color={color}
          transparent
          opacity={isSelected ? 0.35 : 0.15}
          depthWrite={false}
        />
      </mesh>
      <mesh>
        <boxGeometry args={[BOX_W, h, BOX_D]} />
        <meshStandardMaterial color={color} wireframe />
      </mesh>
      <Text
        position={[0, h / 2 + 0.015, 0]}
        fontSize={0.025}
        color={color}
        anchorX="center"
        anchorY="bottom"
        depthOffset={-1}
      >
        {det.name} {Math.round(det.confidence * 100)}%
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
