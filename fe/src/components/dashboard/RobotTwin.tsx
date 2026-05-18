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
import { MathUtils } from 'three';

// 60FPS 기준 lerp 계수. useFrame delta로 정규화해 프레임율 변동에도 일정한 속도.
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

  useFrame((_, delta) => {
    if (!robot || !lutCache || !jointsRef.current) return;

    // 프레임율 독립 lerp 계수 — 60FPS 기준 LERP 를 실제 delta(초)로 정규화
    const t = 1 - Math.pow(1 - LERP, delta * 60);

    const state = useRobotStore.getState().jointState;
    const armState = state[side];
    // 초기값(all zeros)이면 데이터 없음으로 간주 → IDLE_ANGLES_DEG로 lerp
    const hasRealData = armState && armState.angles.some((a) => a !== 0);
    const angles = hasRealData ? armState.angles : IDLE_ANGLES_DEG;
    const gripperPct = armState?.gripper ?? 0;
    const { arm, lp, ld, rp, rd } = jointsRef.current;

    // 1~5축 lerp + 적용 (문자열 조회 없이 캐시된 레퍼런스 사용)
    // ─── 오른팔 부호 반전 매핑 (mirror 보정) ───────────────
    // URDF 모든 조인트가 local axis [0,0,1]을 쓰지만 origin rpy가 달라서
    // mirror(scale X=-1)에 의해 각 조인트가 다르게 영향받음.
    // true 인 인덱스만 부호를 뒤집습니다. 시각적으로 맞을 때까지 토글하며 조정하세요.
    const RIGHT_FLIP = [true, false, false, false, true] as const;
    //                  pan    lift   elbow  wflex  wroll
    // ────────────────────────────────────────────────────
    for (let idx = 0; idx < arm.length; idx++) {
      const sign = (side === 'right' && RIGHT_FLIP[idx]) ? -1 : 1;
      const targetDeg = (angles[idx] ?? 0) * sign;
      const rad = MathUtils.degToRad(targetDeg);

      smoothAngles.current[idx] = MathUtils.lerp(smoothAngles.current[idx], rad, t);
      arm[idx]?.setJointValue(smoothAngles.current[idx]);
    }

    // PincOpen 그리퍼 링키지 LUT 매핑
    smoothGripper.current = MathUtils.lerp(smoothGripper.current, gripperPct, t);
    const motorAngleDeg = smoothGripper.current * 130;
    const clamped = Math.max(
      lutCache[0].motor_deg,
      Math.min(lutCache[lutCache.length - 1].motor_deg, motorAngleDeg),
    );

    let mapped = lutCache[lutCache.length - 1].joint_angles;
    for (let i = 1; i < lutCache.length; i++) {
      if (clamped <= lutCache[i].motor_deg) {
        const ratio = (clamped - lutCache[i - 1].motor_deg) / (lutCache[i].motor_deg - lutCache[i - 1].motor_deg);
        const a = lutCache[i - 1].joint_angles;
        const b = lutCache[i].joint_angles;
        mapped = {
          left_proximal: a.left_proximal + ratio * (b.left_proximal - a.left_proximal),
          left_distal: a.left_distal + ratio * (b.left_distal - a.left_distal),
          right_proximal: a.right_proximal + ratio * (b.right_proximal - a.right_proximal),
          right_distal: a.right_distal + ratio * (b.right_distal - a.right_distal),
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
