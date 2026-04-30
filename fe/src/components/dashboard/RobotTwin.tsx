// ──────────────────────────────────────────────
// RobotTwin — 3D 디지털 트윈 뷰어 파트 (한 팔 기준)
//
// 🔰 이 컴포넌트는 단일 urdf 모델을 렌더링하고, 특정 팔(Zustand의 left/right)
// 상태에 실시간으로 매핑해줍니다. 양팔을 원하면 두 개를 렌더링하면 됩니다.
// ──────────────────────────────────────────────

import { useEffect, useRef, useState } from 'react';
import { useFrame } from '@react-three/fiber';
import { useRobotStore } from '@/stores/useRobotStore';
import URDFLoader from 'urdf-loader';
import type { URDFRobot } from 'urdf-loader';
import { Mesh, MathUtils, Object3D } from 'three';

// 20Hz WS → 60fps 렌더 간격을 부드럽게 이어주는 보간 계수 (0~1, 클수록 빠름)
const LERP = 0.2;

interface LutJointAngles {
  left_proximal: number;
  left_distal: number;
  right_proximal: number;
  right_distal: number;
}

interface LutEntry {
  motor_deg: number;
  joint_angles: LutJointAngles;
}

interface RobotTwinProps {
  /** 어느 쪽 팔 상태를 연동할지 ('left' | 'right') */
  side: 'left' | 'right';
  /** R3F 모델 렌더링 위치 */
  position?: [number, number, number];
  /** R3F 모델 초기 회전 */
  rotation?: [number, number, number];
}

let lutCache: LutEntry[] | null = null;
let lutFetchPromise: Promise<void> | null = null;

export function RobotTwin({ side, position, rotation }: RobotTwinProps) {
  const [robot, setRobot] = useState<URDFRobot | null>(null);
  const smoothAngles = useRef<number[]>([0, 0, 0, 0, 0]);
  const smoothGripper = useRef<number>(0);

  useEffect(() => {
    // 1. LUT(룩업 테이블) 최초 한 번 로드
    if (!lutCache && !lutFetchPromise) {
      lutFetchPromise = fetch('/models/robot/pincopen_lookup_table.json')
        .then((res) => res.json())
        .then((data) => { lutCache = data.table; })
        .catch((err) => console.error('LUT 로딩 실패:', err));
    }

    // 2. URDF 로드
    const loader = new URDFLoader();
    loader.load('/models/robot/so101_pincopen_gripper.urdf', (r: URDFRobot) => {
      r.traverse((c: Object3D) => {
        if (c instanceof Mesh) {
          c.castShadow = true;
          c.receiveShadow = true;
        }
      });
      // URDF의 기본 좌표축 변환 (ROS의 Z-up을 Three.js의 Y-up으로 맞춤)
      r.rotation.x = -Math.PI / 2;
      setRobot(r);
    });
  }, []);

  useFrame(() => {
    if (!robot || !lutCache) return;

    // 1. 실시간 로봇 상태 꺼내기
    const state = useRobotStore.getState().jointState;
    if (!state[side]) return;

    const angles = state[side].angles;
    const gripperPct = state[side].gripper;

    // 2. 1~5축 lerp 후 매핑 (20Hz WS → 60fps 렌더 스무딩)
    // 백엔드는 degree 로 보내고 URDF setJointValue 는 radian 을 받으므로 변환
    const jointNames = ['shoulder_pan', 'shoulder_lift', 'elbow_flex', 'wrist_flex', 'wrist_roll'];
    jointNames.forEach((name, idx) => {
      const rad = MathUtils.degToRad(angles[idx] ?? 0);
      smoothAngles.current[idx] = MathUtils.lerp(smoothAngles.current[idx], rad, LERP);
      if (robot.joints[name]) {
        robot.joints[name].setJointValue(smoothAngles.current[idx]);
      }
    });

    // 3. PincOpen 6축 링키지 매핑 (LUT 사용)
    // 0~1 pct를 0~130도로 변환 (pincopen_digital_twin_guide.md 명세 참고)
    smoothGripper.current = MathUtils.lerp(smoothGripper.current, gripperPct, LERP);
    const motorAngleDeg = smoothGripper.current * 130;
    
    const clamped = Math.max(
      lutCache[0].motor_deg,
      Math.min(lutCache[lutCache.length - 1].motor_deg, motorAngleDeg)
    );
    
    let mapped = lutCache[lutCache.length - 1].joint_angles;

    // 보간(Interpolation) 연산
    for (let i = 1; i < lutCache.length; i++) {
      if (clamped <= lutCache[i].motor_deg) {
        const t = (clamped - lutCache[i - 1].motor_deg) / (lutCache[i].motor_deg - lutCache[i - 1].motor_deg);
        const a = lutCache[i - 1].joint_angles;
        const b = lutCache[i].joint_angles;
        mapped = {
          left_proximal: a.left_proximal + t * (b.left_proximal - a.left_proximal),
          left_distal: a.left_distal + t * (b.left_distal - a.left_distal),
          right_proximal: a.right_proximal + t * (b.right_proximal - a.right_proximal),
          right_distal: a.right_distal + t * (b.right_distal - a.right_distal),
        };
        break;
      }
    }

    // PincOpen URDF 내의 좌우/프록시멀/디스탈 revolute 조인트에 일괄 적용
    if (robot.joints['left_proximal']) robot.joints['left_proximal'].setJointValue(mapped.left_proximal);
    if (robot.joints['left_distal']) robot.joints['left_distal'].setJointValue(mapped.left_distal);
    if (robot.joints['right_proximal']) robot.joints['right_proximal'].setJointValue(mapped.right_proximal);
    if (robot.joints['right_distal']) robot.joints['right_distal'].setJointValue(mapped.right_distal);
  });

  if (!robot) return null;

  return (
    <group position={position} rotation={rotation}>
      <primitive object={robot} />
    </group>
  );
}
