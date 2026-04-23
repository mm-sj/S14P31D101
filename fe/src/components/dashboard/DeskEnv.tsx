// ──────────────────────────────────────────────
// DeskEnv — 3D 환경 (책상 모델 로더)
// ──────────────────────────────────────────────

import { useGLTF } from '@react-three/drei';

interface DeskEnvProps {
  position?: [number, number, number];
  rotation?: [number, number, number];
}

export function DeskEnv({ position, rotation }: DeskEnvProps) {
  // src/assets 밖의 public 폴더에 접근하므로 절대 경로 사용
  const { scene } = useGLTF('/models/env/desk_1200x600x700.glb');

  // 책상 메쉬 그림자 설정
  scene.traverse((node: any) => {
    if (node.isMesh) {
      node.receiveShadow = true;
      // 책상 본체도 그림자를 생성하려면 castShadow = true
      node.castShadow = true;
    }
  });

  return <primitive object={scene} position={position} rotation={rotation} />;
}

// 다음 렌더링 최적화를 위한 프리로드
useGLTF.preload('/models/env/desk_1200x600x700.glb');
