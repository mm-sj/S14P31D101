// ──────────────────────────────────────────────
// useRobotStore — 로봇 실시간 상태 (고빈도 업데이트)
// R3F useFrame 내에서는 useRobotStore.getState()로 직접 접근하여
// React 리렌더링 없이 60FPS를 방어한다.
// ──────────────────────────────────────────────

import { create } from 'zustand';
import type { RobotStoreState, RobotMode, JointState, ArmJointState } from '@/types/robot';

/** 6축 관절 초기값 (rad) — 모든 축 0 */
const INITIAL_ANGLES: number[] = [0, 0, 0, 0, 0, 0];

const INITIAL_ARM: ArmJointState = {
  angles: [...INITIAL_ANGLES],
  gripper: 0,
};

const INITIAL_JOINT_STATE: JointState = {
  left: { ...INITIAL_ARM, angles: [...INITIAL_ANGLES] },
  right: { ...INITIAL_ARM, angles: [...INITIAL_ANGLES] },
};

export const useRobotStore = create<RobotStoreState>()((set) => ({
  mode: 'idle' as RobotMode,
  jointState: INITIAL_JOINT_STATE,
  eStopped: false,

  setMode: (mode: RobotMode) => set({ mode }),

  setJointState: (jointState: JointState) => set({ jointState }),

  setEStopped: (eStopped: boolean) => set({ eStopped }),

  setLeftArm: (arm: ArmJointState) =>
    set((state) => ({
      jointState: { ...state.jointState, left: arm },
    })),

  setRightArm: (arm: ArmJointState) =>
    set((state) => ({
      jointState: { ...state.jointState, right: arm },
    })),
}));
