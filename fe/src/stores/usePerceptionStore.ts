// ──────────────────────────────────────────────
// usePerceptionStore — 비전 및 AI 인식 상태 (고/중빈도)
// YOLO 감지 결과, 자세 분석, 졸음 감지를 분리 관리
// ──────────────────────────────────────────────

import { create } from 'zustand';
import type {
  PerceptionStoreState,
  Detection,
  PostureState,
  DrowsinessState,
} from '@/types/robot';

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

  setDetections: (detections: Detection[]) => set({ detections }),

  setPosture: (posture: PostureState) => set({ posture }),

  setDrowsiness: (drowsiness: DrowsinessState) => set({ drowsiness }),

  setSelectedDetection: (detection) => set({ selectedDetection: detection }),
}));
