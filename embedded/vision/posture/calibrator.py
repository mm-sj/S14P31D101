"""BaselineCalibrator — 개인 정자세 기준값 수집 + delta/gate 질의.

상태를 가진 유일한 자세 감지 모듈. 측정치(pitch, cva_mp, shoulder 3D/px,
yaw)를 일정 시간 누적해 median baseline을 확정한 뒤, 런타임 프레임마다
delta·lean·yaw_gate·distance_invalid 질의에 답한다.
"""

from __future__ import annotations

import numpy as np

from vision.posture.thresholds import (
    BASELINE_DURATION_SEC,
    DISTANCE_INVALID_DELTA_Z_M,
    DISTANCE_INVALID_MAX_Z_M,
    MIN_BASELINE_SHOULDER_DIST_PX,
    VIRTUAL_HIP_OFFSET_M,
    YAW_GATE_DEG,
    YAW_GATE_DIST_RATIO,
)


class BaselineCalibrator:
    """개인 정자세 기준값을 수집해 delta 판정에 사용.

    사용 흐름
    --------
    1) `start(now)` 호출 → 샘플링 시작
    2) 프레임마다 `update(now, pitch, cva_mp)` 호출
       - 샘플링 중이면 내부에 수치 저장
       - 기간(`duration`) 종료되면 median으로 baseline 확정
    3) `calibrated`가 True가 되면 `delta_pitch() / delta_cva()` 로 변화량 조회
    """

    def __init__(self, duration_sec: float = BASELINE_DURATION_SEC) -> None:
        self.duration = duration_sec
        self.baseline_pitch: float | None = None
        self.baseline_cva_mp: float | None = None
        # Trunk lean: 어깨 mid 3D anchor + 가상 hip
        self.baseline_shoulder_3d_mm: np.ndarray | None = None  # shape (3,)
        self.virtual_hip_3d_mm: np.ndarray | None = None
        # 폴백(픽셀) — depth hole 또는 웹캠 모드
        self.baseline_shoulder_px: tuple[int, int] | None = None
        self.baseline_shoulder_dist_px: float | None = None  # 어깨 사이 거리(px)
        # Yaw 게이팅용 baseline
        self.baseline_head_yaw_deg: float | None = None
        self.baseline_shoulder_yaw_deg: float | None = None
        self._collecting: bool = False
        self._start_time: float = 0.0
        self._samples_pitch: list[float] = []
        self._samples_cva: list[float] = []
        self._samples_shoulder_3d_mm: list[np.ndarray] = []
        self._samples_shoulder_px: list[tuple[int, int]] = []
        self._samples_shoulder_dist_px: list[float] = []
        self._samples_head_yaw: list[float] = []
        self._samples_shoulder_yaw: list[float] = []

    def start(self, now: float) -> None:
        """캘리브레이션 재시작 (이전 baseline 리셋)."""
        self._collecting = True
        self._start_time = now
        self._samples_pitch = []
        self._samples_cva = []
        self._samples_shoulder_3d_mm = []
        self._samples_shoulder_px = []
        self._samples_shoulder_dist_px = []
        self._samples_head_yaw = []
        self._samples_shoulder_yaw = []
        self.baseline_pitch = None
        self.baseline_cva_mp = None
        self.baseline_shoulder_3d_mm = None
        self.virtual_hip_3d_mm = None
        self.baseline_shoulder_px = None
        self.baseline_shoulder_dist_px = None
        self.baseline_head_yaw_deg = None
        self.baseline_shoulder_yaw_deg = None

    def update(
        self, now: float,
        pitch: float | None, cva_mp: float | None,
        shoulder_3d_mm: np.ndarray | None = None,
        shoulder_px: tuple[int, int] | None = None,
        shoulder_dist_px: float | None = None,
        head_yaw_deg: float | None = None,
        shoulder_yaw_deg: float | None = None,
    ) -> bool:
        """샘플링 중이면 수집. 기간 종료되면 baseline 계산. 완료 순간에 True."""
        if not self._collecting:
            return False
        if pitch is not None:
            self._samples_pitch.append(pitch)
        if cva_mp is not None:
            self._samples_cva.append(cva_mp)
        if shoulder_3d_mm is not None:
            self._samples_shoulder_3d_mm.append(shoulder_3d_mm)
        if shoulder_px is not None:
            self._samples_shoulder_px.append(shoulder_px)
        if shoulder_dist_px is not None:
            self._samples_shoulder_dist_px.append(shoulder_dist_px)
        if head_yaw_deg is not None:
            self._samples_head_yaw.append(head_yaw_deg)
        if shoulder_yaw_deg is not None:
            self._samples_shoulder_yaw.append(shoulder_yaw_deg)
        if now - self._start_time >= self.duration:
            self._collecting = False
            if self._samples_pitch:
                self.baseline_pitch = float(
                    np.median(np.abs(self._samples_pitch))
                )
            if self._samples_cva:
                self.baseline_cva_mp = float(np.median(self._samples_cva))
            # 어깨 3D anchor + 가상 hip (어깨 바로 아래 OFFSET 만큼)
            if self._samples_shoulder_3d_mm:
                self.baseline_shoulder_3d_mm = np.median(
                    np.stack(self._samples_shoulder_3d_mm), axis=0
                )
                offset = np.array(
                    [0.0, VIRTUAL_HIP_OFFSET_M * 1000.0, 0.0], dtype=float
                )
                self.virtual_hip_3d_mm = self.baseline_shoulder_3d_mm + offset
            if self._samples_shoulder_px:
                xs = [p[0] for p in self._samples_shoulder_px]
                ys = [p[1] for p in self._samples_shoulder_px]
                self.baseline_shoulder_px = (
                    int(np.median(xs)), int(np.median(ys))
                )
            if self._samples_shoulder_dist_px:
                self.baseline_shoulder_dist_px = float(
                    np.median(self._samples_shoulder_dist_px)
                )
            if self._samples_head_yaw:
                self.baseline_head_yaw_deg = float(
                    np.median(self._samples_head_yaw)
                )
            if self._samples_shoulder_yaw:
                self.baseline_shoulder_yaw_deg = float(
                    np.median(self._samples_shoulder_yaw)
                )
            return True
        return False

    @property
    def calibrating(self) -> bool:
        return self._collecting

    @property
    def calibrated(self) -> bool:
        return self.baseline_pitch is not None or self.baseline_cva_mp is not None

    def progress(self, now: float) -> float:
        """샘플링 진행률 (0~1). 샘플링 중 아닐 때는 0."""
        if not self._collecting:
            return 0.0
        return min((now - self._start_time) / self.duration, 1.0)

    def delta_pitch(self, current_pitch: float | None) -> float | None:
        """현재 pitch − baseline pitch (절대값 기준). 양수면 더 숙임."""
        if current_pitch is None or self.baseline_pitch is None:
            return None
        return abs(current_pitch) - self.baseline_pitch

    def delta_cva(self, current_cva: float | None) -> float | None:
        """baseline CVA − 현재 CVA. 양수면 CVA가 떨어짐(거북목 방향)."""
        if current_cva is None or self.baseline_cva_mp is None:
            return None
        return self.baseline_cva_mp - current_cva

    def lean_angle_deg(
        self,
        shoulder_3d_mm_now: np.ndarray | None = None,
        shoulder_px_now: tuple[int, int] | None = None,
    ) -> float | None:
        """현재 척추 벡터(가상 hip → 어깨)와 baseline 척추 벡터의 각도(°).

        3D(D405 depth) 우선. 어깨 depth hole이면 픽셀 기반으로 폴백 추정.
        baseline 미설정·측정 실패 시 None.
        """
        # ── 3D 경로 (가장 정확) ──
        if (
            shoulder_3d_mm_now is not None
            and self.baseline_shoulder_3d_mm is not None
            and self.virtual_hip_3d_mm is not None
        ):
            spine0 = self.virtual_hip_3d_mm - self.baseline_shoulder_3d_mm
            spine_t = self.virtual_hip_3d_mm - shoulder_3d_mm_now
            n0 = float(np.linalg.norm(spine0))
            nt = float(np.linalg.norm(spine_t))
            if n0 < 1e-6 or nt < 1e-6:
                return None
            cos_theta = float(np.dot(spine0, spine_t) / (n0 * nt))
            cos_theta = max(-1.0, min(1.0, cos_theta))
            return float(np.degrees(np.arccos(cos_theta)))

        # ── 픽셀 폴백 (depth hole or 웹캠) ──
        # 척추 길이는 baseline 어깨 사이 거리의 ~2배로 가정. baseline 어깨 px
        # 아래로 spine_len_px 만큼 가상 hip 배치 → 현재 어깨가 baseline 대비
        # 위로 이동한 비율로 lean 각도 근사. (y-변위만 사용, 좌우 시프트는
        # yaw에 흡수되므로 무시.)
        # 안전장치: baseline 어깨 px 거리가 너무 작으면(=사용자가 멀리 앉음)
        # 폴백 신뢰도 낮으므로 비활성.
        if (
            shoulder_px_now is not None
            and self.baseline_shoulder_px is not None
            and self.baseline_shoulder_dist_px is not None
            and self.baseline_shoulder_dist_px >= MIN_BASELINE_SHOULDER_DIST_PX
        ):
            spine_len_px = 2.0 * self.baseline_shoulder_dist_px
            delta_y = float(self.baseline_shoulder_px[1] - shoulder_px_now[1])
            ratio = abs(delta_y) / spine_len_px
            return float(np.degrees(np.arctan(ratio)))

        return None

    def delta_head_yaw(self, yaw_now: float | None) -> float | None:
        """현재 head yaw − baseline. None이면 측정/캘리 불가."""
        if yaw_now is None or self.baseline_head_yaw_deg is None:
            return None
        return yaw_now - self.baseline_head_yaw_deg

    def delta_shoulder_yaw(self, yaw_now: float | None) -> float | None:
        """현재 어깨 yaw − baseline. None이면 측정/캘리 불가."""
        if yaw_now is None or self.baseline_shoulder_yaw_deg is None:
            return None
        return yaw_now - self.baseline_shoulder_yaw_deg

    def is_yaw_gated(
        self,
        head_yaw_now: float | None = None,
        shoulder_yaw_now: float | None = None,
        shoulder_dist_px_now: float | None = None,
    ) -> bool:
        """회전 게이팅 — head/shoulder yaw delta 또는 어깨 폭 축소 중 하나라도
        임계 초과면 True.

        어깨 폭 축소(`shoulder_dist_px / baseline < YAW_GATE_DIST_RATIO`)는
        sidelateral 회전 시 한쪽 어깨가 가려지면서 perspective shortening 으로
        CVA가 떨어지는 케이스를 잡기 위함. yaw 측정 자체가 None일 때도 동작.

        baseline 폴백 안전장치(`baseline_dist_px < MIN_*`) 적용 — 멀리서
        잡힌 baseline은 픽셀 비율 신뢰 불가하므로 폭 신호 비활성.
        """
        d_h = self.delta_head_yaw(head_yaw_now)
        if d_h is not None and abs(d_h) >= YAW_GATE_DEG:
            return True
        d_s = self.delta_shoulder_yaw(shoulder_yaw_now)
        if d_s is not None and abs(d_s) >= YAW_GATE_DEG:
            return True
        if (
            shoulder_dist_px_now is not None
            and self.baseline_shoulder_dist_px is not None
            and self.baseline_shoulder_dist_px >= MIN_BASELINE_SHOULDER_DIST_PX
        ):
            ratio = shoulder_dist_px_now / self.baseline_shoulder_dist_px
            if ratio < YAW_GATE_DIST_RATIO:
                return True
        return False

    def is_distance_invalid(
        self, shoulder_3d_mm_now: np.ndarray | None
    ) -> bool:
        """어깨 3D z가 baseline 대비 너무 멀어졌거나 절대 한계 초과면 True.

        depth 정보 없으면 False (판정 보류 안 함 — 픽셀 폴백 안전장치가
        대신 lean 폴백을 막아준다).
        """
        if shoulder_3d_mm_now is None:
            return False
        z_m = float(shoulder_3d_mm_now[2]) / 1000.0
        if z_m > DISTANCE_INVALID_MAX_Z_M:
            return True
        if self.baseline_shoulder_3d_mm is not None:
            base_z_m = float(self.baseline_shoulder_3d_mm[2]) / 1000.0
            if z_m - base_z_m > DISTANCE_INVALID_DELTA_Z_M:
                return True
        return False
