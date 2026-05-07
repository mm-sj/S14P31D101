import { useRef, useEffect, useState } from 'react';
import { useFrame } from '@react-three/fiber';
import { Text } from '@react-three/drei';
import * as THREE from 'three';
import { usePerceptionStore } from '@/stores/usePerceptionStore';
import type { Detection } from '@/types/robot';

const BOX_W  = 0.06;
const BOX_D  = 0.06;
const LERP   = 0.15;   // 위치 보간 속도
const TTL_MS = 800;    // 마지막 감지 후 박스 유지 시간 (ms)

function calcH(det: Detection) {
  return det.size3d?.h ? Math.min(Math.max(det.size3d.h, 0.02), 0.3) : 0.08;
}

// ── 개별 박스: position은 useFrame이 전담, prop으로 받지 않음 ──
interface TrackedBoxProps {
  det: Detection;
  isSelected: boolean;
  onSelect: () => void;
}

function TrackedBox({ det, isSelected, onSelect }: TrackedBoxProps) {
  const groupRef  = useRef<THREE.Group>(null);
  const targetRef = useRef({ x: det.position3d!.x, z: det.position3d!.y });
  const hRef      = useRef(calcH(det));

  // 타겟 좌표 + 높이 최신화 (React 렌더에서 스냅하지 않고 lerp가 따라감)
  useEffect(() => {
    if (det.position3d) {
      targetRef.current = { x: det.position3d.x, z: det.position3d.y };
    }
    hRef.current = calcH(det);
  }, [det]);

  // 최초 마운트 시 초기 위치 세팅
  useEffect(() => {
    if (groupRef.current && det.position3d) {
      groupRef.current.position.set(
        det.position3d.x,
        hRef.current / 2 + 0.002,
        det.position3d.y,
      );
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 매 프레임 lerp (React 리렌더 없이 Three.js 오브젝트 직접 조작)
  useFrame(() => {
    if (!groupRef.current) return;
    const g = groupRef.current;
    g.position.x = THREE.MathUtils.lerp(g.position.x, targetRef.current.x, LERP);
    g.position.z = THREE.MathUtils.lerp(g.position.z, targetRef.current.z, LERP);
    g.position.y = hRef.current / 2 + 0.002;
  });

  const h     = calcH(det);
  const color = isSelected ? '#a78bfa' : det.isDisplaced ? '#f97316' : '#22d3ee';

  if (!det.position3d) return null;

  return (
    <group ref={groupRef}>
      {/* 채워진 면 */}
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

      {/* 와이어프레임 외곽선 */}
      <mesh>
        <boxGeometry args={[BOX_W, h, BOX_D]} />
        <meshStandardMaterial color={color} wireframe />
      </mesh>

      {/* 라벨 */}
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

// ── TTL 관리: 마지막 감지 후 TTL_MS 동안 박스 유지 ──
interface TrackedEntry {
  det: Detection;
  lastSeenAt: number;
}

export function DetectionBoxes() {
  const detections        = usePerceptionStore((s) => s.detections);
  const selectedDetection = usePerceptionStore((s) => s.selectedDetection);
  const setSelected       = usePerceptionStore((s) => s.setSelectedDetection);

  const mapRef = useRef<Map<string, TrackedEntry>>(new Map());
  const [tracked, setTracked] = useState<Map<string, TrackedEntry>>(new Map());

  // 새 detections 수신 → 맵 업데이트
  useEffect(() => {
    const now = Date.now();
    for (const det of detections) {
      mapRef.current.set(det.objectId, { det, lastSeenAt: now });
    }
    setTracked(new Map(mapRef.current));
  }, [detections]);

  // 매 프레임 TTL 만료 체크 (만료 시에만 state 업데이트)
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
      setTracked(new Map(mapRef.current));
    }
  });

  return (
    <>
      {[...tracked.entries()].map(([id, { det }]) => (
        <TrackedBox
          key={id}
          det={det}
          isSelected={selectedDetection?.objectId === id}
          onSelect={() => setSelected(selectedDetection?.objectId === id ? null : det)}
        />
      ))}
    </>
  );
}
