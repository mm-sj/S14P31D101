"""D405 + YOLOv8 pose 연결 — 거북목 수치 검증 스크립트.

목적
----
- 실제로 앉아서 정자세 / 거북목 자세를 취하며
  `shoulder_z - head_z` 수치가 얼마나 나오는지 직접 확인
- 2.5cm(0.025m) 임계값이 현실적인지 물리치료 기준으로 검증
- depth hole 빈도 / 유효 범위 파악

실행
----
    python posture_verify.py
    python posture_verify.py --save  # CSV 자동 저장 (ground truth 수집용)

조작
----
    n : 누르는 동안 → "정상" 라벨
    t : 누르는 동안 → "거북목" 라벨
    r : 라벨 리셋 (unlabeled)
    s : 현재 수치 스냅샷 터미널 출력
    q : 종료
"""

from __future__ import annotations

import argparse
import csv
import time
from pathlib import Path

import cv2
import numpy as np

from vision.vision_D405_camera import D405Camera
from vision.vision_pose import (
    FaceAnalyzer,
    FaceMetrics,
    MPPoseDetector,
    MPPoseLandmarks,
    PoseDetector,
    PoseLandmarks,
)
from vision.vision_utils import put_korean


# ── 시각화 색상 ────────────────────────────────────────────────────────
COLOR_OK      = (0, 255, 0)    # 정상 (초록)
COLOR_WARN    = (0, 165, 255)  # 경계 (주황)
COLOR_ALERT   = (0, 0, 255)    # 거북목 (빨강)
COLOR_HOLE    = (128, 128, 128) # depth hole (회색)
COLOR_TEXT    = (255, 255, 255)
COLOR_LABEL   = (0, 200, 255)  # ground truth 라벨 (노랑)
COLOR_LEAN    = (255, 255, 0)  # 시안 — trunk lean (BGR)
COLOR_INVALID = (100, 100, 100)  # 회색 — 거리 한계 측정 보류 (BGR)
COLOR_YAW     = (200, 0, 200)    # 자홍 — 회전 게이팅 (BGR)


# ── 임계값: forward_offset (기존) ─────────────────────────────────────
THRESHOLD_M   = 0.025   # 2.5cm — forward_offset 거북목 판정 기준
WARN_M        = 0.015   # 1.5cm — forward_offset 경계 구간

# ── 임계값: 3D CVA (물리치료 표준) ─────────────────────────────────────
# CVA (Craniovertebral Angle): 귀-어깨 3D 벡터가 수평선과 이루는 각도.
#   정자세(귀가 어깨 바로 위) ≈ 80~90°
#   거북목(귀가 앞으로 돌출)  → 감소
# 카메라가 정면·수평으로 배치되어 카메라 Y축이 실제 수직과 일치한다고 가정
# (책상 47.5cm 높이 정면 배치). 기울어져 있으면 1회 캘리브레이션 필요.
CVA_THRESHOLD_DEG = 52.0   # 이 미만이면 거북목 (실측 기반, 거북목 최대값 54.9° 안전선)
CVA_WARN_DEG      = 56.0   # 경계 구간 (정상 최소값 56.2° 바로 아래)

# ── 임계값: MediaPipe head pose pitch (절대 기준, fallback용) ──────────
# baseline 캘리브레이션 전이나 측정 실패 시에만 쓰는 fallback 임계값.
# 평상시에는 delta 임계값이 메인.
PITCH_WARN_DEG      = 20.0
PITCH_THRESHOLD_DEG = 25.0

# ── Delta 임계값 (baseline 캘리브레이션 기반 — 메인) ───────────────────
# 데이터 분석 결과(BJY/KKH) 기반 공통 값. 개인 정자세 대비 변화량(delta).
# pitch: 값이 커지는 방향(앞으로 숙임)으로 delta 양수
# cva:   값이 작아지는 방향(목이 앞으로 나감)으로 delta 양수
PITCH_DELTA_WARN    = 5.0   # baseline 대비 5° 더 숙이면 경계
PITCH_DELTA_TURTLE  = 7.0
CVA_MP_DELTA_WARN   = 5.0   # baseline 대비 CVA 5° 떨어지면 경계
CVA_MP_DELTA_TURTLE = 8.0

# ── Baseline 캘리브레이션 설정 ────────────────────────────────────────
BASELINE_DURATION_SEC = 3.0   # 샘플링 길이

# ── Depth 유효 범위 (카메라 모델별 오버라이드) ─────────────────────────
# D405Camera.is_depth_valid()의 기본값(10~70cm)은 D405 근거리 스펙 기준.
# 현재 D456으로 교체 운영 중이므로 사용자 트래킹 범위에 맞춰 확장.
# D456 유효범위: 0.2m ~ 5m. 사용자는 의자에 앉아 약 50~100cm 거리에 위치.
DEPTH_MIN_M = 0.20   # 20cm
DEPTH_MAX_M = 1.20   # 1.2m — 뒷배경 분리 목적의 상한

# ── Trunk lean 감지 (가상 hip 기반 척추 축) ────────────────────────────
# baseline 시점 어깨 mid를 anchor로 잡고, 그 바로 아래 VIRTUAL_HIP_OFFSET_M
# 만큼에 가상 hip을 배치 → baseline 척추 벡터 정의. 매 프레임 어깨 mid 위치
# 변화로 척추가 카메라 쪽으로 기울어진 각도(lean_deg) 측정.
# trunk_lean이면 거북목 판정 보류 — 곧은 척추로 상체 숙임/거북목 분리 목적.
VIRTUAL_HIP_OFFSET_M = 0.30   # 좌위 어깨-허리 가정 거리 (카메라 +Y 축 = 아래)
LEAN_THRESHOLD_DEG   = 10.0   # 척추가 baseline 대비 이만큼 기울면 lean
LEAN_WARN_DEG        = 6.0    # 경계 (참고용, 현 우선순위 로직엔 미사용)

# ── Yaw 게이팅 (회전 시 lean + 거북목 모두 invalid — hard 게이팅) ──────
# 머리/어깨가 baseline 대비 회전했거나 어깨 폭이 baseline 대비 일정 비율
# 미만이면(=한쪽이 카메라에 가까워지는 sidelateral 회전) lean·거북목 모두
# 측정 신뢰 불가 → MAIN=YAW_INVALID. 회전 중 perspective shortening으로
# CVA가 떨어져 turtle_neck 오판하던 문제 차단.
YAW_GATE_DEG        = 15.0   # head/shoulder yaw delta 임계
YAW_GATE_DIST_RATIO = 0.75   # 어깨 폭 baseline 대비 이 비율 미만이면 회전

# ── 픽셀 폴백 안전장치 ─────────────────────────────────────────────────
# baseline 어깨 사이 거리(px)가 이 값 미만이면 사용자가 너무 멀리 있다는
# 뜻 → 픽셀 폴백 정확도 신뢰 불가 → lean 픽셀 폴백 비활성.
MIN_BASELINE_SHOULDER_DIST_PX = 50.0

# ── 거리 한계 invalid (D405/D456 인지 한계 + 의자 뒤로 기댐) ─────────────
# baseline 시점 어깨 z 대비 너무 멀어졌거나 절대 깊이가 일정 이상이면
# 모든 거북목/lean 판정 보류 (MAIN=DISTANCE_INVALID).
DISTANCE_INVALID_DELTA_Z_M = 0.15  # baseline 대비 +15cm 이상 멀어지면 invalid
DISTANCE_INVALID_MAX_Z_M   = 1.00  # 절대 깊이 1.0m 초과면 invalid (D456 권장 트래킹 범위 안전선)


def _depth_in_range(depth_m) -> bool:
    """compute_* 함수용 depth 유효성 체크 (D456 범위)."""
    if depth_m is None:
        return False
    return DEPTH_MIN_M <= depth_m <= DEPTH_MAX_M


# ══════════════════════════════════════════════════════════════════════
# Baseline 캘리브레이션
# ══════════════════════════════════════════════════════════════════════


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

        3D(D456 depth) 우선. 어깨 depth hole이면 픽셀 기반으로 폴백 추정.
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


def compute_shoulder_geometry(
    cam: D405Camera,
    frame,
    pose: PoseLandmarks,
) -> tuple[np.ndarray | None, tuple[int, int] | None, float | None]:
    """어깨 mid의 (3D mm, 픽셀, 어깨 사이 px 거리) 추출.

    - 3D는 D456 depth 유효할 때만 반환, hole이면 None.
    - 픽셀 / 어깨 거리는 좌·우 어깨 keypoint만 보이면 항상 산출.
    - 어깨 keypoint 미검출 시 (None, None, None).
    """
    ls, rs = pose.left_shoulder, pose.right_shoulder
    if not (ls and rs):
        return None, None, None

    mid_u = int((ls.x + rs.x) / 2)
    mid_v = int((ls.y + rs.y) / 2)
    dist_px = float(np.hypot(ls.x - rs.x, ls.y - rs.y))

    shoulder_3d_mm: np.ndarray | None = None
    depth_m = cam.sample_depth(frame, mid_u, mid_v, window=7)
    if _depth_in_range(depth_m):
        shoulder_3d_mm = np.asarray(
            cam.deproject(mid_u, mid_v, depth_m), dtype=float
        )

    return shoulder_3d_mm, (mid_u, mid_v), dist_px


def compute_shoulder_yaw_deg(
    cam: D405Camera,
    frame,
    pose: PoseLandmarks,
) -> float | None:
    """좌·우 어깨 3D z 차이로 어깨 라인의 yaw(회전) 각도(°) 추정.

    카메라 frame 기준: 정면(yaw=0)이면 좌·우 어깨 z가 같음. 사용자가
    오른쪽으로 회전하면 왼 어깨 z↓·우 어깨 z↑ → atan2(dz, dx)로 산출.
    좌·우 어깨 둘 다 depth 유효해야 함, 아니면 None.
    """
    ls, rs = pose.left_shoulder, pose.right_shoulder
    if not (ls and rs):
        return None
    ls_depth = cam.sample_depth(frame, int(ls.x), int(ls.y), window=5)
    rs_depth = cam.sample_depth(frame, int(rs.x), int(rs.y), window=5)
    if not (_depth_in_range(ls_depth) and _depth_in_range(rs_depth)):
        return None
    ls_3d = np.asarray(cam.deproject(int(ls.x), int(ls.y), ls_depth), dtype=float)
    rs_3d = np.asarray(cam.deproject(int(rs.x), int(rs.y), rs_depth), dtype=float)
    vec = rs_3d - ls_3d  # 좌→우 어깨 벡터
    dx = float(vec[0])
    dz = float(vec[2])
    if abs(dx) + abs(dz) < 1.0:  # mm 단위, 거의 0이면 의미 없음
        return None
    return float(np.degrees(np.arctan2(dz, dx)))


def status_from_delta(
    delta_pitch: float | None,
    delta_cva: float | None,
) -> str:
    """delta 기반 단일 지표 상태. 둘 다 None이면 invalid."""
    statuses: list[str] = []

    if delta_pitch is not None:
        if delta_pitch >= PITCH_DELTA_TURTLE:
            statuses.append("turtle_neck")
        elif delta_pitch >= PITCH_DELTA_WARN:
            statuses.append("warning")
        else:
            statuses.append("normal")

    if delta_cva is not None:
        if delta_cva >= CVA_MP_DELTA_TURTLE:
            statuses.append("turtle_neck")
        elif delta_cva >= CVA_MP_DELTA_WARN:
            statuses.append("warning")
        else:
            statuses.append("normal")

    if not statuses:
        return "invalid"
    priority = {"invalid": 0, "normal": 1, "warning": 2, "turtle_neck": 3}
    return max(statuses, key=lambda s: priority[s])


def compute_forward_offset(
    cam: D405Camera,
    frame,
    pose: PoseLandmarks,
) -> dict:
    """어깨 중점 Z - 코 Z = forward_offset(m) 계산.

    Returns
    -------
    dict with keys:
        shoulder_z, head_z, forward_offset, depth_valid, hole_shoulder, hole_head
    """
    ls, rs, nose = pose.left_shoulder, pose.right_shoulder, pose.nose

    result = {
        "shoulder_z": None,
        "head_z": None,
        "forward_offset": None,
        "depth_valid": False,
        "hole_shoulder": False,
        "hole_head": False,
    }

    # 어깨 중점 depth 샘플링
    if ls and rs:
        mid_u = int((ls.x + rs.x) / 2)
        mid_v = int((ls.y + rs.y) / 2)
        s_depth = cam.sample_depth(frame, mid_u, mid_v, window=7)
        if s_depth is None:
            result["hole_shoulder"] = True
        else:
            result["shoulder_z"] = s_depth

    # 코 depth 샘플링
    if nose:
        h_depth = cam.sample_depth(frame, int(nose.x), int(nose.y), window=5)
        if h_depth is None:
            result["hole_head"] = True
        else:
            result["head_z"] = h_depth

    # forward_offset 계산
    if result["shoulder_z"] is not None and result["head_z"] is not None:
        offset = result["shoulder_z"] - result["head_z"]
        result["forward_offset"] = offset
        # 두 값 모두 D456 트래킹 범위(0.2~1.2m)인지 체크
        result["depth_valid"] = (
            _depth_in_range(result["shoulder_z"])
            and _depth_in_range(result["head_z"])
        )

    return result


def compute_cva_3d(
    cam: D405Camera,
    frame,
    pose: PoseLandmarks,
) -> dict:
    """3D Craniovertebral Angle (CVA) 계산.

    좌/우 귀-어깨 쌍을 각각 3D 좌표로 역투영한 뒤, 각 쌍이
    수평선과 이루는 각도를 구해 평균을 낸다.

    수식
    ----
        v          = ear_3d - shoulder_3d         (mm, 카메라 프레임)
        vertical   = |v.y|                        (카메라 +Y = 아래)
        horizontal = sqrt(v.x^2 + v.z^2)          (좌우 + 앞뒤)
        CVA(deg)   = degrees(atan2(vertical, horizontal))

    Returns
    -------
    dict with keys:
        cva_left_deg, cva_right_deg, cva_mean_deg,
        status ("normal"|"warning"|"turtle_neck"|"invalid"),
        valid (bool)
    """
    result = {
        "cva_left_deg": None,
        "cva_right_deg": None,
        "cva_mean_deg": None,
        "status": "invalid",
        "valid": False,
    }

    def _get_3d(kp, window: int = 5):
        """Keypoint (u,v) → 3D (x,y,z) mm. 실패 시 None.

        유효 depth 범위는 D456 트래킹 범위(DEPTH_MIN_M ~ DEPTH_MAX_M).
        """
        if kp is None:
            return None
        u, v = int(kp.x), int(kp.y)
        depth_m = cam.sample_depth(frame, u, v, window=window)
        if not _depth_in_range(depth_m):
            return None
        return np.asarray(cam.deproject(u, v, depth_m), dtype=float)

    def _cva_pair(ear_3d, shoulder_3d):
        if ear_3d is None or shoulder_3d is None:
            return None
        v = ear_3d - shoulder_3d  # 어깨 → 귀
        vertical = float(abs(v[1]))
        horizontal = float(np.sqrt(v[0] ** 2 + v[2] ** 2))
        if vertical + horizontal < 1.0:  # mm 단위, 거의 0이면 의미 없음
            return None
        return float(np.degrees(np.arctan2(vertical, horizontal)))

    left_ear_3d       = _get_3d(pose.left_ear)
    right_ear_3d      = _get_3d(pose.right_ear)
    left_shoulder_3d  = _get_3d(pose.left_shoulder)
    right_shoulder_3d = _get_3d(pose.right_shoulder)

    cva_l = _cva_pair(left_ear_3d, left_shoulder_3d)
    cva_r = _cva_pair(right_ear_3d, right_shoulder_3d)
    result["cva_left_deg"]  = cva_l
    result["cva_right_deg"] = cva_r

    values = [v for v in (cva_l, cva_r) if v is not None]
    if values:
        mean = sum(values) / len(values)
        result["cva_mean_deg"] = mean
        result["valid"] = True
        if mean >= CVA_WARN_DEG:
            result["status"] = "normal"
        elif mean >= CVA_THRESHOLD_DEG:
            result["status"] = "warning"
        else:
            result["status"] = "turtle_neck"

    return result


def compute_cva_mp(mp_pose: MPPoseLandmarks | None) -> dict:
    """MediaPipe Pose world landmarks(미터 단위, hip 원점) 기반 CVA.

    depth 카메라 없이 단일 RGB 입력만으로 계산됨.
    귀-어깨 3D 벡터가 수평선과 이루는 각도 (도).

    Returns
    -------
    dict: cva_left_deg, cva_right_deg, cva_mean_deg, status, valid
    """
    result = {
        "cva_left_deg": None,
        "cva_right_deg": None,
        "cva_mean_deg": None,
        "status": "invalid",
        "valid": False,
    }
    if mp_pose is None:
        return result

    def _cva_pair(ear, shoulder):
        if ear is None or shoulder is None:
            return None
        v_x = ear.x - shoulder.x
        v_y = ear.y - shoulder.y
        v_z = ear.z - shoulder.z
        vertical = float(abs(v_y))
        horizontal = float(np.sqrt(v_x ** 2 + v_z ** 2))
        if vertical + horizontal < 1e-4:  # 미터 단위, 거의 0이면 의미 없음
            return None
        return float(np.degrees(np.arctan2(vertical, horizontal)))

    cva_l = _cva_pair(mp_pose.left_ear, mp_pose.left_shoulder)
    cva_r = _cva_pair(mp_pose.right_ear, mp_pose.right_shoulder)
    result["cva_left_deg"] = cva_l
    result["cva_right_deg"] = cva_r

    values = [v for v in (cva_l, cva_r) if v is not None]
    if values:
        mean = sum(values) / len(values)
        result["cva_mean_deg"] = mean
        result["valid"] = True
        if mean >= CVA_WARN_DEG:
            result["status"] = "normal"
        elif mean >= CVA_THRESHOLD_DEG:
            result["status"] = "warning"
        else:
            result["status"] = "turtle_neck"

    return result


def draw_overlay(
    image: np.ndarray,
    pose: PoseLandmarks,
    metrics: dict,
    cva_metrics: dict,
    cva_mp_metrics: dict,
    face_metrics: FaceMetrics | None,
    calibrator: BaselineCalibrator,
    ground_truth: bool | None,
    fps: float,
    lean_deg: float | None = None,
    shoulder_3d_mm: np.ndarray | None = None,
    shoulder_yaw_deg: float | None = None,
    shoulder_dist_px: float | None = None,
) -> np.ndarray:
    """화면에 keypoint, 수치, 상태 오버레이."""
    vis = image.copy()
    h, w = vis.shape[:2]

    # ── Pitch 상태 산출 ──
    pitch = face_metrics.head_pitch_deg if face_metrics else None
    if pitch is None:
        pitch_status = "invalid"
    else:
        abs_pitch = abs(pitch)
        if abs_pitch >= PITCH_THRESHOLD_DEG:
            pitch_status = "turtle_neck"
        elif abs_pitch >= PITCH_WARN_DEG:
            pitch_status = "warning"
        else:
            pitch_status = "normal"

    # ── 조합 판정 (MAIN) ──
    # 우선순위: calibrated된 경우 delta 기반(개인 기준 변화량) > 절대 임계값 fallback
    cva_mp_cur = cva_mp_metrics["cva_mean_deg"]
    d_pitch = calibrator.delta_pitch(pitch)
    d_cva   = calibrator.delta_cva(cva_mp_cur)

    if calibrator.calibrated:
        main_status = status_from_delta(d_pitch, d_cva)
        main_mode = "delta"
    else:
        priority = {"invalid": 0, "normal": 1, "warning": 2, "turtle_neck": 3}
        p_prio = priority[pitch_status]
        cmp_prio = priority[cva_mp_metrics["status"]]
        main_status = pitch_status if p_prio >= cmp_prio else cva_mp_metrics["status"]
        main_mode = "abs"

    # ── Yaw 게이팅 (hard) — head/shoulder yaw + 어깨 폭 비율 통합 ──
    # 회전 중에는 lean이 잘못 발화할 뿐 아니라 perspective shortening으로
    # CVA가 떨어져 turtle_neck 오판도 발생 → 거북목 판정까지 보류.
    head_yaw_now = face_metrics.head_yaw_deg if face_metrics else None
    yaw_gated = calibrator.is_yaw_gated(
        head_yaw_now, shoulder_yaw_deg, shoulder_dist_px
    )

    # ── Trunk lean override (yaw 게이팅 안 됐을 때만) ──
    # 척추 자체가 기울었으면 거북목 판정 보류 (정자세-상체숙임 vs 거북목 분리 목적).
    # 단, base가 이미 turtle_neck이면 override 안 함 — CVA/pitch가 명확히
    # 거북목이라고 말하면 "lean+turtle 복합"(모니터로 목 빼기)이므로 turtle 우선.
    if (
        not yaw_gated
        and lean_deg is not None
        and lean_deg >= LEAN_THRESHOLD_DEG
        and main_status != "turtle_neck"
    ):
        main_status = "posture_lean"
        main_mode = "lean"

    # ── Yaw invalid override (lean 다음 적용 — lean도 덮어씀) ──
    # 회전 중엔 거북목·lean·CVA 모두 신뢰 불가 → 측정 보류. 사용자에게
    # "정면 응시" 안내 의미.
    if yaw_gated:
        main_status = "yaw_invalid"
        main_mode = "yaw"

    # ── 거리 한계 invalid (최우선 override) ──
    # 어깨가 baseline 대비 너무 멀어졌거나 카메라 인지 한계 초과 → 모든
    # 거북목/lean 판정 보류. 의자 뒤로 기댄 케이스 등.
    if calibrator.is_distance_invalid(shoulder_3d_mm):
        main_status = "distance_invalid"
        main_mode = "dist"

    main_color = {
        "normal":           COLOR_OK,
        "warning":          COLOR_WARN,
        "turtle_neck":      COLOR_ALERT,
        "posture_lean":     COLOR_LEAN,
        "yaw_invalid":      COLOR_YAW,
        "distance_invalid": COLOR_INVALID,
    }.get(main_status, COLOR_HOLE)

    # ── FaceMesh 468 landmark 점으로 그리기 (옵션 B 시각화) ──
    # 조합 상태에 따라 색상: 정상=초록, 경계=주황, 거북목=빨강
    if face_metrics is not None and face_metrics.landmarks_px is not None:
        for (fx, fy) in face_metrics.landmarks_px:
            cv2.circle(vis, (int(fx), int(fy)), 1, main_color, -1)

    # ── keypoint 그리기 ──
    pts = [pose.nose, pose.left_ear, pose.right_ear,
           pose.left_shoulder, pose.right_shoulder]
    for p in pts:
        if p:
            cv2.circle(vis, (int(p.x), int(p.y)), 5, COLOR_OK, -1)

    # 어깨 라인
    ls, rs = pose.left_shoulder, pose.right_shoulder
    if ls and rs:
        cv2.line(vis, (int(ls.x), int(ls.y)), (int(rs.x), int(rs.y)),
                 (0, 200, 255), 2)
        mid = (int((ls.x + rs.x) / 2), int((ls.y + rs.y) / 2))
        cv2.circle(vis, mid, 6, (0, 200, 255), -1)
        # 코-어깨중점 라인
        if pose.nose:
            cv2.line(vis, (int(pose.nose.x), int(pose.nose.y)), mid,
                     (255, 200, 0), 2)

    # ── 수치 패널 ──
    offset = metrics["forward_offset"]

    if offset is None:
        # depth hole 또는 keypoint 미검출
        if metrics["hole_shoulder"] or metrics["hole_head"]:
            status_text = "DEPTH HOLE"
            status_color = COLOR_HOLE
        else:
            status_text = "KEYPOINT MISSING"
            status_color = COLOR_HOLE
        offset_text = "offset = ---"
    elif not metrics["depth_valid"]:
        status_text = "RANGE OUT"
        status_color = COLOR_WARN
        offset_text = f"offset = {offset*100:+.1f} cm  [범위 밖]"
    elif offset >= THRESHOLD_M:
        status_text = "TURTLE NECK"
        status_color = COLOR_ALERT
        offset_text = f"offset = {offset*100:+.1f} cm  > {THRESHOLD_M*100:.1f}cm"
    elif offset >= WARN_M:
        status_text = "WARNING"
        status_color = COLOR_WARN
        offset_text = f"offset = {offset*100:+.1f} cm"
    else:
        status_text = "NORMAL"
        status_color = COLOR_OK
        offset_text = f"offset = {offset*100:+.1f} cm"

    # ── MP-CVA 텍스트 (메인 판정용 — RGB만으로 계산) ──
    cva_mp_mean = cva_mp_metrics["cva_mean_deg"]
    cva_mp_status = cva_mp_metrics["status"]
    if cva_mp_mean is None:
        cva_mp_text = "CVA(mp) = ---"
    else:
        cva_mp_text = f"CVA(mp) = {cva_mp_mean:.1f}° [{cva_mp_status}]"

    # ── Depth CVA 텍스트 (참고용 — D405 depth 기반) ──
    cva_mean = cva_metrics["cva_mean_deg"]
    cva_status = cva_metrics["status"]
    if cva_mean is None:
        cva_text = "CVA(depth) = ---"
    else:
        cva_text = f"CVA(depth) = {cva_mean:.1f}° [{cva_status}]"

    # ── 개별 지표 텍스트 ──
    pitch_text = (
        f"pitch={pitch:+.1f}° [{pitch_status}]" if pitch is not None else "pitch=---"
    )
    if lean_deg is None:
        lean_text = "lean=---"
    else:
        lean_tag = "LEAN" if lean_deg >= LEAN_THRESHOLD_DEG else (
            "warn" if lean_deg >= LEAN_WARN_DEG else "ok"
        )
        if yaw_gated:
            lean_tag += "/YAW-GATED"
        lean_text = f"lean={lean_deg:.1f}° [{lean_tag}]"

    # ── baseline / delta 텍스트 ──
    if calibrator.calibrated:
        b_pitch = calibrator.baseline_pitch
        b_cva   = calibrator.baseline_cva_mp
        base_text = (
            f"baseline: pitch={b_pitch:+.1f}°  cva_mp={b_cva:.1f}°"
            if b_pitch is not None and b_cva is not None else
            f"baseline: pitch={b_pitch if b_pitch is not None else '---'}  "
            f"cva_mp={b_cva if b_cva is not None else '---'}"
        )
        delta_text = (
            f"delta: pitch={d_pitch:+.1f}°  cva_mp={d_cva:+.1f}°"
            if d_pitch is not None and d_cva is not None else
            f"delta: pitch={d_pitch if d_pitch is not None else '---'}  "
            f"cva_mp={d_cva if d_cva is not None else '---'}"
        )
    else:
        base_text = "baseline: (미설정 — 'b' 눌러 캘리브레이션)"
        delta_text = ""

    # ── 상태 박스: MAIN + baseline/delta + 개별 지표 ──
    cv2.rectangle(vis, (0, 0), (w, 200), (0, 0, 0), -1)
    # MAIN (+ 판정 모드)
    cv2.putText(vis, f"MAIN: {main_status.upper()}  [{main_mode}]", (10, 38),
                cv2.FONT_HERSHEY_SIMPLEX, 1.0, main_color, 2)
    # baseline / delta — base_text는 미캘리 시 한글 포함
    vis = put_korean(vis, base_text, (10, 50), color=(0, 220, 220), size=14)
    if delta_text:
        cv2.putText(vis, delta_text, (10, 84),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 220, 220), 1)
    # 개별 지표 — pitch + lean, CVA(MP), CVA(depth), offset
    cv2.putText(vis, f"{pitch_text}  {lean_text}", (10, 108),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, COLOR_TEXT, 1)
    cv2.putText(vis, cva_mp_text, (10, 128),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, COLOR_TEXT, 1)
    cv2.putText(vis, f"[ref] {cva_text}", (10, 148),
                cv2.FONT_HERSHEY_SIMPLEX, 0.45, (180, 180, 180), 1)
    cv2.putText(vis, f"[ref] {offset_text}", (10, 166),
                cv2.FONT_HERSHEY_SIMPLEX, 0.45, (180, 180, 180), 1)
    if face_metrics and face_metrics.head_yaw_deg is not None:
        yr_text = (
            f"yaw={face_metrics.head_yaw_deg:+.1f}° "
            f"roll={face_metrics.head_roll_deg:+.1f}°"
        )
        cv2.putText(vis, yr_text, (10, 188),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.42, (150, 150, 150), 1)

    # 기존 offset 기준 status_text는 사용 안 함 (참고용으로만 남김)
    _ = status_text
    _ = status_color

    # depth 세부 수치
    sz = metrics["shoulder_z"]
    hz = metrics["head_z"]
    detail = (
        f"shoulder_z={sz*100:.1f}cm  head_z={hz*100:.1f}cm"
        if sz and hz else
        f"shoulder_z={'HOLE' if metrics['hole_shoulder'] else f'{sz*100:.1f}cm' if sz else '---'}"
        f"  head_z={'HOLE' if metrics['hole_head'] else f'{hz*100:.1f}cm' if hz else '---'}"
    )
    cv2.putText(vis, detail, (10, h - 50),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (180, 180, 180), 1)

    # ground truth 라벨
    if ground_truth is not None:
        gt_text = "LABEL: 거북목" if ground_truth else "LABEL: 정상"
        vis = put_korean(vis, gt_text, (10, h - 48), color=COLOR_LABEL, size=20)

    # FPS + 조작 안내
    vis = put_korean(
        vis,
        f"FPS:{fps:.1f}  b=캘리브레이션  1~5=normal  6~9,0=turtle  r=리셋  s=스냅샷  q=종료",
        (10, h - 21), color=(180, 180, 180), size=13,
    )

    # 임계값 기준선 표시 (수직 게이지)
    if offset is not None and metrics["depth_valid"]:
        _draw_gauge(vis, offset, x=w - 40, y_top=90, y_bot=h - 70)

    # ── 캘리브레이션 중 오버레이 ──
    if calibrator.calibrating:
        now = time.monotonic()
        ratio = calibrator.progress(now)
        remaining = max(calibrator.duration * (1.0 - ratio), 0.0)

        # 반투명 배경
        overlay = vis.copy()
        cx, cy = w // 2, h // 2
        cv2.rectangle(overlay, (cx - 280, cy - 80), (cx + 280, cy + 80),
                      (0, 0, 0), -1)
        vis = cv2.addWeighted(overlay, 0.75, vis, 0.25, 0)

        # 문구
        vis = put_korean(vis, "CALIBRATING — 바른 자세 유지",
                         (cx - 260, cy - 54), color=(0, 255, 255), size=24)
        vis = put_korean(vis, f"{remaining:.1f}s 남음",
                         (cx - 60, cy - 18), color=(255, 255, 255), size=26)
        # 진행 바
        bar_w = 500
        filled = int(bar_w * ratio)
        cv2.rectangle(vis, (cx - bar_w // 2, cy + 40),
                      (cx - bar_w // 2 + bar_w, cy + 60), (80, 80, 80), 2)
        cv2.rectangle(vis, (cx - bar_w // 2, cy + 40),
                      (cx - bar_w // 2 + filled, cy + 60), (0, 255, 255), -1)

    return vis


def _draw_gauge(
    image: np.ndarray,
    offset_m: float,
    x: int,
    y_top: int,
    y_bot: int,
) -> None:
    """오른쪽에 수직 게이지로 offset 시각화."""
    gauge_h = y_bot - y_top
    max_m = 0.08  # 8cm 기준 풀스케일

    # 배경
    cv2.rectangle(image, (x - 10, y_top), (x + 10, y_bot), (50, 50, 50), -1)

    # 현재값 바
    fill = min(abs(offset_m) / max_m, 1.0)
    fill_h = int(gauge_h * fill)
    color = COLOR_ALERT if offset_m >= THRESHOLD_M else (
        COLOR_WARN if offset_m >= WARN_M else COLOR_OK
    )
    cv2.rectangle(image,
                  (x - 8, y_bot - fill_h),
                  (x + 8, y_bot),
                  color, -1)

    # 임계값 선 (2.5cm)
    thresh_y = y_bot - int(gauge_h * THRESHOLD_M / max_m)
    cv2.line(image, (x - 12, thresh_y), (x + 12, thresh_y), COLOR_ALERT, 1)
    cv2.putText(image, "2.5", (x - 9, thresh_y - 3),
                cv2.FONT_HERSHEY_SIMPLEX, 0.35, COLOR_ALERT, 1)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="yolov8n-pose.pt")
    parser.add_argument("--save", action="store_true",
                        help="CSV 저장 (기본: 팀원별 자동 파일명)")
    parser.add_argument("--user", default="unknown",
                        help="측정 대상자 이름 (alice, bob, ...)")
    parser.add_argument("--out", default=None,
                        help="CSV 출력 경로. 미지정 시 posture_<user>_<timestamp>.csv")
    args = parser.parse_args()

    # 파일명 자동 생성: posture_<user>_YYYYMMDD_HHMMSS.csv
    if args.save and args.out is None:
        stamp = time.strftime("%Y%m%d_%H%M%S")
        args.out = f"posture_{args.user}_{stamp}.csv"

    cam = D405Camera(width=1280, height=720, fps=30)
    detector = PoseDetector(model_path=args.model, conf=0.4)
    face_analyzer = FaceAnalyzer()     # MediaPipe FaceLandmarker (468점)
    mp_pose_detector = MPPoseDetector()  # MediaPipe Pose Landmarker (world 3D 33점)
    calibrator = BaselineCalibrator()  # 개인 정자세 기준값 수집기

    csv_file = None
    csv_writer = None
    if args.save:
        csv_file = open(args.out, "w", newline="", encoding="utf-8")
        csv_writer = csv.writer(csv_file)
        csv_writer.writerow([
            "timestamp", "user", "pose_label",
            "shoulder_z_m", "head_z_m",
            "forward_offset_m", "depth_valid",
            "hole_shoulder", "hole_head",
            "cva_left_deg", "cva_right_deg", "cva_mean_deg", "cva_status",
            "cva_mp_left_deg", "cva_mp_right_deg", "cva_mp_mean_deg", "cva_mp_status",
            "pitch_deg", "yaw_deg", "roll_deg",
            "baseline_pitch_deg", "baseline_cva_mp_deg",
            "delta_pitch_deg", "delta_cva_mp_deg",
            "shoulder_3d_x_mm", "shoulder_3d_y_mm", "shoulder_3d_z_mm",
            "lean_deg",
            "main_status",
            "ground_truth",
        ])
        print(f"CSV 저장 시작: {args.out}")

    cam.start()
    print("=" * 60)
    print(f"거북목 검증/데이터 수집 — user={args.user}")
    print("  [MAIN]   baseline 캘리브레이션 후 delta 기반 판정")
    print(f"           delta 임계값: pitch +{PITCH_DELTA_WARN:.0f}/{PITCH_DELTA_TURTLE:.0f}°, "
          f"cva_mp +{CVA_MP_DELTA_WARN:.0f}/{CVA_MP_DELTA_TURTLE:.0f}°")
    print(f"  [fallback] 절대 임계값: pitch {PITCH_WARN_DEG:.0f}/{PITCH_THRESHOLD_DEG:.0f}°, "
          f"cva_mp {CVA_WARN_DEG:.0f}/{CVA_THRESHOLD_DEG:.0f}°")
    print(f"  [LEAN]   lean ≥ {LEAN_THRESHOLD_DEG:.0f}° 면 거북목 판정 보류 (POSTURE_LEAN). "
          f"가상 hip 어깨 −{VIRTUAL_HIP_OFFSET_M*100:.0f}cm")
    print(f"  [YAW]    head/shoulder yaw delta ≥ {YAW_GATE_DEG:.0f}° 또는 어깨 폭 < baseline×{YAW_GATE_DIST_RATIO:.2f} → "
          f"YAW_INVALID (lean·거북목 모두 보류)")
    print(f"  [DIST]   어깨 z > {DISTANCE_INVALID_MAX_Z_M:.2f}m 또는 baseline +{DISTANCE_INVALID_DELTA_Z_M*100:.0f}cm 멀어지면 "
          f"전체 invalid (DISTANCE_INVALID)")
    print("-" * 60)
    print("  [캘리브레이션]")
    print(f"    b : {BASELINE_DURATION_SEC:.0f}초간 바른 자세 샘플링 → 개인 baseline 설정")
    print("  [라벨 키 — 지정 후 프레임마다 자동 기록]")
    print("    1~5 : normal_1 ~ normal_5   (정상 자세 5종)")
    print("    6~9,0 : turtle_1 ~ turtle_5 (거북목 자세 5종)")
    print("    r   : 라벨 리셋 (unlabeled)")
    print("  [기타]")
    print("    s : 현재 수치 스냅샷")
    print("    q : 종료")
    print("=" * 60)

    # 키 → 라벨 매핑
    label_map = {
        ord("1"): "normal_1", ord("2"): "normal_2", ord("3"): "normal_3",
        ord("4"): "normal_4", ord("5"): "normal_5",
        ord("6"): "turtle_1", ord("7"): "turtle_2", ord("8"): "turtle_3",
        ord("9"): "turtle_4", ord("0"): "turtle_5",
    }

    pose_label: str | None = None   # 현재 라벨 (None이면 unlabeled)
    sample_counts: dict[str, int] = {}  # 라벨별 누적 프레임 수
    fps = 0.0
    t_prev = time.monotonic()

    try:
        while True:
            frame = cam.read()
            if frame is None:
                continue

            t_now = time.monotonic()
            fps = 0.9 * fps + 0.1 * (1.0 / max(t_now - t_prev, 1e-6))
            t_prev = t_now

            pose = detector.detect(frame.color)

            if pose is not None:
                metrics = compute_forward_offset(cam, frame, pose)
                cva_metrics = compute_cva_3d(cam, frame, pose)
                mp_pose = mp_pose_detector.detect(frame.color)
                cva_mp_metrics = compute_cva_mp(mp_pose)
                face_metrics = face_analyzer.analyze(frame.color)
                # 어깨 mid 기하 (lean 판정용) — 3D 우선, 픽셀 폴백
                shoulder_3d_mm, shoulder_px, shoulder_dist_px = (
                    compute_shoulder_geometry(cam, frame, pose)
                )
                shoulder_yaw = compute_shoulder_yaw_deg(cam, frame, pose)
                head_yaw = face_metrics.head_yaw_deg if face_metrics else None

                # baseline 캘리브레이션 샘플링 업데이트
                pitch_cur  = face_metrics.head_pitch_deg if face_metrics else None
                cva_mp_cur = cva_mp_metrics["cva_mean_deg"]
                if calibrator.update(
                    t_now, pitch_cur, cva_mp_cur,
                    shoulder_3d_mm, shoulder_px, shoulder_dist_px,
                    head_yaw, shoulder_yaw,
                ):
                    anchor_str = (
                        f"shoulder=({calibrator.baseline_shoulder_3d_mm[0]/1000:+.2f},"
                        f"{calibrator.baseline_shoulder_3d_mm[1]/1000:+.2f},"
                        f"{calibrator.baseline_shoulder_3d_mm[2]/1000:+.2f})m"
                        if calibrator.baseline_shoulder_3d_mm is not None
                        else f"shoulder_px={calibrator.baseline_shoulder_px}"
                    )
                    print(
                        f"[CALIBRATION] baseline 설정 완료 — "
                        f"pitch={calibrator.baseline_pitch:.1f}°  "
                        f"cva_mp={calibrator.baseline_cva_mp:.1f}°  "
                        f"{anchor_str}"
                    )
                # 현재 lean 각도 (캘리 안 됐으면 None)
                lean_deg = calibrator.lean_angle_deg(shoulder_3d_mm, shoulder_px)

                # bool ground_truth (draw_overlay 기존 시그니처 호환): "normal_*"면 False, "turtle_*"면 True
                gt_bool: bool | None = None
                if pose_label:
                    gt_bool = pose_label.startswith("turtle")

                vis = draw_overlay(
                    frame.color, pose, metrics, cva_metrics, cva_mp_metrics,
                    face_metrics, calibrator, gt_bool, fps,
                    lean_deg=lean_deg,
                    shoulder_3d_mm=shoulder_3d_mm,
                    shoulder_yaw_deg=shoulder_yaw,
                    shoulder_dist_px=shoulder_dist_px,
                )

                # ── 현재 라벨 / user / 샘플 수 표시 ──
                h_vis = vis.shape[0]
                label_disp = pose_label if pose_label else "unlabeled"
                count = sample_counts.get(f"{args.user}/{label_disp}", 0) if pose_label else 0
                cv2.putText(
                    vis,
                    f"user={args.user}  label={label_disp}  n={count}",
                    (10, h_vis - 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, COLOR_LABEL, 2,
                )

                # CSV 기록 (라벨 있을 때만)
                if csv_writer and pose_label is not None:
                    pitch_v = face_metrics.head_pitch_deg if face_metrics else None
                    yaw_v   = face_metrics.head_yaw_deg   if face_metrics else None
                    roll_v  = face_metrics.head_roll_deg  if face_metrics else None

                    # baseline / delta / MAIN 계산 (기록용)
                    b_pitch_v = calibrator.baseline_pitch
                    b_cva_v   = calibrator.baseline_cva_mp
                    d_pitch_v = calibrator.delta_pitch(pitch_v)
                    d_cva_v   = calibrator.delta_cva(cva_mp_metrics["cva_mean_deg"])
                    if calibrator.calibrated:
                        main_v = status_from_delta(d_pitch_v, d_cva_v)
                    else:
                        prio = {"invalid": 0, "normal": 1, "warning": 2, "turtle_neck": 3}
                        # fallback: pitch 절대 임계값 + cva_mp 상태 worst-wins
                        abs_p = abs(pitch_v) if pitch_v is not None else None
                        if abs_p is None:
                            ps = "invalid"
                        elif abs_p >= PITCH_THRESHOLD_DEG:
                            ps = "turtle_neck"
                        elif abs_p >= PITCH_WARN_DEG:
                            ps = "warning"
                        else:
                            ps = "normal"
                        cs = cva_mp_metrics["status"]
                        main_v = ps if prio[ps] >= prio[cs] else cs

                    # yaw 게이팅 (hard) + lean override + 거리 한계 (draw_overlay와 동일 우선순위)
                    yaw_gated_v = calibrator.is_yaw_gated(
                        head_yaw, shoulder_yaw, shoulder_dist_px
                    )
                    if (
                        not yaw_gated_v
                        and lean_deg is not None
                        and lean_deg >= LEAN_THRESHOLD_DEG
                        and main_v != "turtle_neck"
                    ):
                        main_v = "posture_lean"
                    if yaw_gated_v:
                        main_v = "yaw_invalid"
                    if calibrator.is_distance_invalid(shoulder_3d_mm):
                        main_v = "distance_invalid"

                    sx, sy, sz = (
                        (shoulder_3d_mm[0], shoulder_3d_mm[1], shoulder_3d_mm[2])
                        if shoulder_3d_mm is not None else (None, None, None)
                    )

                    csv_writer.writerow([
                        f"{t_now:.3f}",
                        args.user,
                        pose_label,
                        f"{metrics['shoulder_z']:.4f}" if metrics["shoulder_z"] else "",
                        f"{metrics['head_z']:.4f}" if metrics["head_z"] else "",
                        f"{metrics['forward_offset']:.4f}" if metrics["forward_offset"] else "",
                        metrics["depth_valid"],
                        metrics["hole_shoulder"],
                        metrics["hole_head"],
                        f"{cva_metrics['cva_left_deg']:.2f}"  if cva_metrics["cva_left_deg"]  is not None else "",
                        f"{cva_metrics['cva_right_deg']:.2f}" if cva_metrics["cva_right_deg"] is not None else "",
                        f"{cva_metrics['cva_mean_deg']:.2f}"  if cva_metrics["cva_mean_deg"]  is not None else "",
                        cva_metrics["status"],
                        f"{cva_mp_metrics['cva_left_deg']:.2f}"  if cva_mp_metrics["cva_left_deg"]  is not None else "",
                        f"{cva_mp_metrics['cva_right_deg']:.2f}" if cva_mp_metrics["cva_right_deg"] is not None else "",
                        f"{cva_mp_metrics['cva_mean_deg']:.2f}"  if cva_mp_metrics["cva_mean_deg"]  is not None else "",
                        cva_mp_metrics["status"],
                        f"{pitch_v:.2f}" if pitch_v is not None else "",
                        f"{yaw_v:.2f}"   if yaw_v   is not None else "",
                        f"{roll_v:.2f}"  if roll_v  is not None else "",
                        f"{b_pitch_v:.2f}" if b_pitch_v is not None else "",
                        f"{b_cva_v:.2f}"   if b_cva_v   is not None else "",
                        f"{d_pitch_v:.2f}" if d_pitch_v is not None else "",
                        f"{d_cva_v:.2f}"   if d_cva_v   is not None else "",
                        f"{sx:.1f}" if sx is not None else "",
                        f"{sy:.1f}" if sy is not None else "",
                        f"{sz:.1f}" if sz is not None else "",
                        f"{lean_deg:.2f}" if lean_deg is not None else "",
                        main_v,
                        "turtle" if gt_bool else "normal",
                    ])
                    # 샘플 카운트 누적
                    key_ = f"{args.user}/{pose_label}"
                    sample_counts[key_] = sample_counts.get(key_, 0) + 1
            else:
                # pose 미검출
                vis = frame.color.copy()
                cv2.putText(vis, "POSE NOT DETECTED", (20, 50),
                            cv2.FONT_HERSHEY_SIMPLEX, 1.0, COLOR_ALERT, 2)

            # depth colormap 우측 소형 표시
            h, w = vis.shape[:2]
            depth_small = cv2.resize(frame.depth_colormap, (w // 4, h // 4))
            vis[h - h//4:h, w - w//4:w] = depth_small

            cv2.imshow("Posture Verify — D405", vis)

            key = cv2.waitKey(1) & 0xFF

            if key == ord("q"):
                break

            elif key == ord("b"):
                calibrator.start(time.monotonic())
                print(f"[CALIBRATION] 시작 — {BASELINE_DURATION_SEC:.0f}초간 바른 자세 유지")

            elif key in label_map:
                pose_label = label_map[key]
                print(f"[LABEL] → {pose_label}  (user={args.user})")

            elif key == ord("r"):
                pose_label = None
                print("[LABEL] → 리셋 (unlabeled)")

            elif key == ord("s"):
                # 스냅샷: MAIN(조합) + pitch + CVA(MP) | ref: CVA(depth), offset
                priority = {"invalid": 0, "normal": 1, "warning": 2, "turtle_neck": 3}

                # pitch 개별 상태
                p_status = "invalid"
                pitch_part = "pitch=---"
                if face_metrics and face_metrics.head_pitch_deg is not None:
                    p = face_metrics.head_pitch_deg
                    abs_p = abs(p)
                    if abs_p >= PITCH_THRESHOLD_DEG:
                        p_status = "turtle_neck"
                    elif abs_p >= PITCH_WARN_DEG:
                        p_status = "warning"
                    else:
                        p_status = "normal"
                    pitch_part = f"pitch={p:+.1f}° [{p_status}]"

                # CVA(MP) — 메인
                cmp_status = cva_mp_metrics["status"]
                cva_mp_part = (
                    f"cva_mp={cva_mp_metrics['cva_mean_deg']:.1f}° [{cmp_status}]"
                    if cva_mp_metrics["cva_mean_deg"] is not None else "cva_mp=---"
                )

                # CVA(depth) — 참고
                c_status = cva_metrics["status"]
                cva_depth_part = (
                    f"cva_d={cva_metrics['cva_mean_deg']:.1f}° [{c_status}]"
                    if cva_metrics["cva_mean_deg"] is not None else "cva_d=---"
                )

                # MAIN: calibrated면 delta 기반, 아니면 절대 worst-wins
                d_p = calibrator.delta_pitch(
                    face_metrics.head_pitch_deg if face_metrics else None
                )
                d_c = calibrator.delta_cva(cva_mp_metrics["cva_mean_deg"])
                if calibrator.calibrated:
                    main = status_from_delta(d_p, d_c)
                    mode_part = "delta"
                else:
                    main = p_status if priority[p_status] >= priority[cmp_status] else cmp_status
                    mode_part = "abs"

                # yaw 게이팅 (hard) + lean override + 거리 한계 (draw_overlay/CSV와 동일 우선순위)
                yaw_gated_s = calibrator.is_yaw_gated(
                    head_yaw, shoulder_yaw, shoulder_dist_px
                )
                if (
                    not yaw_gated_s
                    and lean_deg is not None
                    and lean_deg >= LEAN_THRESHOLD_DEG
                    and main != "turtle_neck"
                ):
                    main = "posture_lean"
                    mode_part = "lean"
                if yaw_gated_s:
                    main = "yaw_invalid"
                    mode_part = "yaw"
                if calibrator.is_distance_invalid(shoulder_3d_mm):
                    main = "distance_invalid"
                    mode_part = "dist"
                lean_part = (
                    f"lean={lean_deg:.1f}°" if lean_deg is not None else "lean=---"
                )
                if yaw_gated_s:
                    lean_part += " [YAW-GATED]"

                # baseline/delta 출력 파트
                if calibrator.calibrated:
                    base_part = (
                        f"base(pitch={calibrator.baseline_pitch:.1f}°, "
                        f"cva_mp={calibrator.baseline_cva_mp:.1f}°)"
                    )
                    delta_part = (
                        f"delta(pitch={d_p:+.1f}°, cva_mp={d_c:+.1f}°)"
                        if d_p is not None and d_c is not None else
                        f"delta(pitch={d_p}, cva_mp={d_c})"
                    )
                else:
                    base_part = "base(미설정)"
                    delta_part = ""

                offset_part = (
                    f"offset={metrics['forward_offset']*100:+.2f}cm"
                    if metrics["forward_offset"] is not None else "offset=---"
                )

                label_part = pose_label if pose_label else "unlabeled"

                print(
                    f"[SNAP] user={args.user}  MAIN={main.upper()} [{mode_part}]  "
                    f"{base_part}  {delta_part}  | "
                    f"{pitch_part}  {lean_part}  {cva_mp_part}  "
                    f"[ref] {cva_depth_part}  {offset_part}  label={label_part}"
                )

    finally:
        cam.stop()
        face_analyzer.close()
        mp_pose_detector.close()
        if csv_file:
            csv_file.close()
            print(f"CSV 저장 완료: {args.out}")
            print("라벨별 수집 샘플 수:")
            for k, v in sorted(sample_counts.items()):
                print(f"  {k}: {v}")
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()