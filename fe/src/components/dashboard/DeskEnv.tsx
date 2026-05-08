import { useEffect } from 'react';
import { useGLTF } from '@react-three/drei';

interface DeskEnvProps {
  position?: [number, number, number];
  rotation?: [number, number, number];
}

export function DeskEnv({ position, rotation }: DeskEnvProps) {
  const { scene } = useGLTF('/models/env/desk_1200x600x700.glb');

  // 정적 오브젝트 — 마운트 시 1회만 실행
  useEffect(() => {
    scene.traverse((node: any) => {
      if (node.isMesh) {
        node.castShadow = true;
        node.receiveShadow = true;
        // 위치가 변하지 않으므로 매 프레임 행렬 재계산 건너뜀
        node.matrixAutoUpdate = false;
        node.updateMatrix();
      }
    });
  }, [scene]);

  return <primitive object={scene} position={position} rotation={rotation} />;
}

useGLTF.preload('/models/env/desk_1200x600x700.glb');
