import { Text } from '@react-three/drei';
import { usePerceptionStore } from '@/stores/usePerceptionStore';

// position3d: x=책상 좌우, y=책상 앞뒤, z=물체 높이(m)
const BOX_W = 0.06;
const BOX_D = 0.06;

export function DetectionBoxes() {
  const detections = usePerceptionStore((s) => s.detections);

  return (
    <>
      {detections.map((det) => {
        if (!det.position3d) return null;
        const { x, y } = det.position3d;
        const h = det.size3d?.h
          ? Math.min(Math.max(det.size3d.h, 0.02), 0.3)
          : 0.08; // size3d 없으면 8cm 기본값
        const color = det.isDisplaced ? '#f97316' : '#22d3ee';

        return (
          <group key={det.objectId} position={[x, h / 2, y]}>
            <mesh>
              <boxGeometry args={[BOX_W, h, BOX_D]} />
              <meshStandardMaterial color={color} transparent opacity={0.15} depthWrite={false} />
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
      })}
    </>
  );
}
