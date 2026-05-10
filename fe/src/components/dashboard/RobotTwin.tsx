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

const LERP = 0.2;

// 모듈 레벨 상수 — useFrame 내부에서 매 프레임 재생성 방지
const ARM_JOINT_NAMES = ['shoulder_pan', 'shoulder_lift', 'elbow_flex', 'wrist_flex', 'wrist_roll'] as const;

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

// 조인트 레퍼런스 캐시 타입
interface JointRef { setJointValue: (v: number) => void }
interface CachedJoints {
  arm: (JointRef | undefined)[];
  lp?: JointRef; ld?: JointRef; rp?: JointRef; rd?: JointRef;
}

export function RobotTwin({ side, position, rotation }: RobotTwinProps) {
  const [robot, setRobot] = useState<URDFRobot | null>(null);
  const smoothAngles  = useRef<number[]>([0, 0, 0, 0, 0]);
  const smoothGripper = useRef<number>(0);
  // 조인트 레퍼런스 캐시 — 로봇 로드 후 한 번만 빌드, useFrame에서 문자열 조회 제거
  const jointsRef = useRef<CachedJoints | null>(null);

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
      r.rotation.x = -Math.PI / 2;
      setRobot(r);
    });
  }, []);

  // 로봇 로드 완료 시 조인트 레퍼런스 캐시 빌드
  useEffect(() => {
    if (!robot) return;
    jointsRef.current = {
      arm: ARM_JOINT_NAMES.map((n) => robot.joints[n] as JointRef | undefined),
      lp: robot.joints['left_proximal']  as JointRef | undefined,
      ld: robot.joints['left_distal']    as JointRef | undefined,
      rp: robot.joints['right_proximal'] as JointRef | undefined,
      rd: robot.joints['right_distal']   as JointRef | undefined,
    };
  }, [robot]);

  useFrame(() => {
    if (!robot || !lutCache || !jointsRef.current) return;

    const state = useRobotStore.getState().jointState;
    if (!state[side]) return;

    const angles     = state[side].angles;
    const gripperPct = state[side].gripper;
    const { arm, lp, ld, rp, rd } = jointsRef.current;

    // 1~5축 lerp + 적용 (문자열 조회 없이 캐시된 레퍼런스 사용)
    for (let idx = 0; idx < arm.length; idx++) {
      const rad = MathUtils.degToRad(angles[idx] ?? 0);
      smoothAngles.current[idx] = MathUtils.lerp(smoothAngles.current[idx], rad, LERP);
      arm[idx]?.setJointValue(smoothAngles.current[idx]);
    }

    // PincOpen 그리퍼 링키지 LUT 매핑
    smoothGripper.current = MathUtils.lerp(smoothGripper.current, gripperPct, LERP);
    const motorAngleDeg = smoothGripper.current * 130;
    const clamped = Math.max(
      lutCache[0].motor_deg,
      Math.min(lutCache[lutCache.length - 1].motor_deg, motorAngleDeg),
    );

    let mapped = lutCache[lutCache.length - 1].joint_angles;
    for (let i = 1; i < lutCache.length; i++) {
      if (clamped <= lutCache[i].motor_deg) {
        const t = (clamped - lutCache[i - 1].motor_deg) / (lutCache[i].motor_deg - lutCache[i - 1].motor_deg);
        const a = lutCache[i - 1].joint_angles;
        const b = lutCache[i].joint_angles;
        mapped = {
          left_proximal:  a.left_proximal  + t * (b.left_proximal  - a.left_proximal),
          left_distal:    a.left_distal    + t * (b.left_distal    - a.left_distal),
          right_proximal: a.right_proximal + t * (b.right_proximal - a.right_proximal),
          right_distal:   a.right_distal   + t * (b.right_distal   - a.right_distal),
        };
        break;
      }
    }

    lp?.setJointValue(mapped.left_proximal);
    ld?.setJointValue(mapped.left_distal);
    rp?.setJointValue(mapped.right_proximal);
    rd?.setJointValue(mapped.right_distal);
  });

  if (!robot) return null;

  return (
    <group position={position} rotation={rotation}>
      <primitive object={robot} />
    </group>
  );
}
