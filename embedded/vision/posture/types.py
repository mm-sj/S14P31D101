"""PostureResult — PostureEngine이 프레임당 반환하는 결과 묶음.

UI 오버레이, CSV 기록, WebSocket 송신이 모두 같은 결과 객체를 소비하도록
설계. dict 기반 원천 metrics도 함께 유지해 기존 호출지 하위호환성 보장.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from vision.vision_pose import FaceMetrics, MPPoseLandmarks, PoseLandmarks


@dataclass
class PostureResult:
    # ── MAIN 판정 ────────────────────────────────────────────────────
    main_status: str           # normal | warning | turtle_neck | posture_lean | yaw_invalid | distance_invalid | invalid
    main_mode: str             # delta | abs | lean | yaw | dist

    # ── 원천 검출 결과 ──────────────────────────────────────────────
    pose: PoseLandmarks
    face_metrics: FaceMetrics | None
    mp_pose: MPPoseLandmarks | None

    # ── 기하 metrics (dict — 기존 draw_overlay/CSV 호환) ────────────
    forward_offset_metrics: dict   # compute_forward_offset 반환
    cva_depth_metrics: dict        # compute_cva_3d 반환
    cva_mp_metrics: dict           # compute_cva_mp 반환

    # ── 어깨 기하 ────────────────────────────────────────────────────
    shoulder_3d_mm: np.ndarray | None
    shoulder_px: tuple[int, int] | None
    shoulder_dist_px: float | None
    shoulder_yaw_deg: float | None

    # ── 자세 해석 ────────────────────────────────────────────────────
    lean_deg: float | None
    yaw_gated: bool
    distance_invalid: bool

    # ── baseline / delta ────────────────────────────────────────────
    delta_pitch: float | None
    delta_cva: float | None

    # ── 캘리브레이션 이벤트 ─────────────────────────────────────────
    calibration_just_completed: bool = False

    # ── 편의 accessor (face_metrics 언래핑) ──────────────────────────
    @property
    def pitch_deg(self) -> float | None:
        return self.face_metrics.head_pitch_deg if self.face_metrics else None

    @property
    def head_yaw_deg(self) -> float | None:
        return self.face_metrics.head_yaw_deg if self.face_metrics else None

    @property
    def head_roll_deg(self) -> float | None:
        return self.face_metrics.head_roll_deg if self.face_metrics else None

    @property
    def cva_mp_mean_deg(self) -> float | None:
        return self.cva_mp_metrics.get("cva_mean_deg")
