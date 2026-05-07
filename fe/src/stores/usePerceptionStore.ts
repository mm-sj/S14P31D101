import { create } from 'zustand';
import type {
  PerceptionStoreState,
  Detection,
  PostureState,
  PosturePoint,
  DrowsinessState,
} from '@/types/robot';

const HISTORY_MAX = 60; // 최대 60포인트 (3s 간격 기준 약 3분)

const INITIAL_POSTURE: PostureState = {
  mainStatus: 'normal',
  mainMode: 'sitting',
  pitchDeg: null,
  cvaMpMeanDeg: null,
  leanDeg: null,
  deltaPitch: null,
  deltaCva: null,
  calibrated: false,
};

const INITIAL_DROWSINESS: DrowsinessState = {
  isDrowsy: false,
  earValue: 0,
  closedDuration: 0,
};

export const usePerceptionStore = create<PerceptionStoreState>()((set) => ({
  detections: [] as Detection[],
  posture: INITIAL_POSTURE,
  drowsiness: INITIAL_DROWSINESS,
  selectedDetection: null,
  postureHistory: [],

  setDetections: (detections) => set({ detections }),

  // setPosture 호출 시 history 버퍼에 자동 append
  setPosture: (posture) =>
    set((s) => {
      const point: PosturePoint = {
        t: Date.now(),
        pitchDeg: posture.pitchDeg,
        status: posture.mainStatus,
      };
      const postureHistory = [...s.postureHistory, point].slice(-HISTORY_MAX);
      return { posture, postureHistory };
    }),

  setDrowsiness: (drowsiness) => set({ drowsiness }),

  setSelectedDetection: (detection) => set({ selectedDetection: detection }),

  appendPostureHistory: (point) =>
    set((s) => ({
      postureHistory: [...s.postureHistory, point].slice(-HISTORY_MAX),
    })),

  clearPostureHistory: () => set({ postureHistory: [] }),
}));
