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

// ─── idle 자세 조정 (도 단위) ───────────────────
// joint 순서: shoulder_pan / shoulder_lift / elbow_flex / wrist_flex / wrist_roll
const IDLE_ANGLES_DEG = [-90, -100, 90, 60, 0];
// ────────────────────────────────────────────────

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
  /** R3F 모델 스케일 — 오른팔 mirror 대칭에 사용 ([-1,1,1]) */
  scale?: [number, number, number];
}

let lutCache: LutEntry[] | null = null;
let lutFetchPromise: Promise<void> | null = null;

// 조인트 레퍼런스 캐시 타입
interface JointRef { setJointValue: (v: number) => void }
interface CachedJoints {
  arm: (JointRef | undefined)[];
  lp?: JointRef; ld?: JointRef; rp?: JointRef; rd?: JointRef;
}

export function RobotTwin({ side, position, rotation, scale }: RobotTwinProps) {
  const [robot, setRobot] = useState<URDFRobot | null>(null);
  const smoothAngles = useRef<number[]>(IDLE_ANGLES_DEG.map(MathUtils.degToRad));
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
      r.rotation.x = -Math.PI / 2;
      setRobot(r);
    });
  }, []);

  // 그림자 세팅 — STL/DAE 비동기 로드 대응을 위해 별도 effect 에서 polling.
  useEffect(() => {
    if (!robot) return;
    const applyToTree = () => {
      robot.traverse((c: Object3D) => {
        if (!(c instanceof Mesh)) return;
        c.castShadow = true;
        c.receiveShadow = true;
      });
    };
    applyToTree();
    const timers = [100, 300, 600, 1000].map((ms) => setTimeout(applyToTree, ms));
    return () => timers.forEach(clearTimeout);
  }, [robot]);

  // 로봇 로드 완료 시 조인트 레퍼런스 캐시 빌드
  useEffect(() => {
    if (!robot) return;
    jointsRef.current = {
      arm: ARM_JOINT_NAMES.map((n) => robot.joints[n] as JointRef | undefined),
      lp: robot.joints['left_proximal'] as JointRef | undefined,
      ld: robot.joints['left_distal'] as JointRef | undefined,
      rp: robot.joints['right_proximal'] as JointRef | undefined,
      rd: robot.joints['right_distal'] as JointRef | undefined,
    };
  }, [robot]);

  useFrame(() => {
    if (!robot || !lutCache || !jointsRef.current) return;

    const state = useRobotStore.getState().jointState;
    const armState = state[side];
    // 초기값(all zeros)이면 데이터 없음으로 간주 → IDLE_ANGLES_DEG로 lerp
    const hasRealData = armState && armState.angles.some((a) => a !== 0);
    const angles = hasRealData ? armState.angles : IDLE_ANGLES_DEG;
    const gripperPct = armState?.gripper ?? 0;
    const { arm, lp, ld, rp, rd } = jointsRef.current;

    // 1~5축 lerp + 적용 (문자열 조회 없이 캐시된 레퍼런스 사용)
    for (let idx = 0; idx < arm.length; idx++) {
      // 오른쪽 팔일 경우 거울상(scale X=-1) 시각적 축 반전을 상쇄하기 위해 각도 부호를 뒤집습니다.
      // - 실제 하드웨어에서 오는 데이터(hasRealData)만 뒤집어야 합니다.
      // - IDLE_ANGLES_DEG는 왼팔 기준으로 작성되어 있으므로, 거울상 모델에 그대로 넣으면 완벽한 대칭(거울상)이 됩니다.
      const sign = (hasRealData && side === 'right' && (idx === 0 || idx === 4)) ? -1 : 1;
      const targetDeg = (angles[idx] ?? 0) * sign;
      const rad = MathUtils.degToRad(targetDeg);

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
          left_proximal: a.left_proximal + t * (b.left_proximal - a.left_proximal),
          left_distal: a.left_distal + t * (b.left_distal - a.left_distal),
          right_proximal: a.right_proximal + t * (b.right_proximal - a.right_proximal),
          right_distal: a.right_distal + t * (b.right_distal - a.right_distal),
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
    <group position={position} rotation={rotation} scale={scale}>
      <primitive object={robot} />
    </group>
  );
}
