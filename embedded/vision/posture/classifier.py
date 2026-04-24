"""자세 상태 분류 로직 — override 우선순위 포함.

판정 흐름
---------
    base_status()       : pitch + cva_mp 기반 base 상태 (delta | abs)
    ↓
    resolve_main_status(): override 적용 (lean / yaw / distance)
    → 최종 MAIN

override 우선순위 (상위가 하위를 덮음):
    1. distance_invalid  (어깨 z 거리 한계)
    2. yaw_invalid       (머리/어깨 회전 또는 어깨 폭 축소)
    3. posture_lean      (상체가 기울어짐; base가 이미 turtle_neck이면 적용 안 함)
    4. base_status       (delta 또는 abs)

verify 스크립트의 draw_overlay / CSV writer / snapshot 세 곳이 모두 이 두
함수를 공유하면서, 오버라이드 규칙을 한 곳에서만 관리.
"""

from __future__ import annotations

from vision.posture.calibrator import BaselineCalibrator
from vision.posture.thresholds import (
    CVA_MP_DELTA_TURTLE,
    CVA_MP_DELTA_WARN,
    LEAN_THRESHOLD_DEG,
    PITCH_DELTA_TURTLE,
    PITCH_DELTA_WARN,
    PITCH_THRESHOLD_DEG,
    PITCH_WARN_DEG,
)


# 상태 심각도 우선순위 (높을수록 우선). invalid는 "측정 불가" — 정상보다 약함.
PRIORITY = {"invalid": 0, "normal": 1, "warning": 2, "turtle_neck": 3}


def status_from_delta(
    delta_pitch: float | None,
    delta_cva: float | None,
) -> str:
    """delta 기반 단일 지표 상태. 둘 다 None이면 invalid.

    pitch/cva 각각 자체 임계로 normal/warning/turtle_neck 분류 후 worst-wins.
    """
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
    return max(statuses, key=lambda s: PRIORITY[s])


def pitch_abs_status(pitch: float | None) -> str:
    """pitch 절대값 기반 abs 임계 상태 (baseline 미설정 fallback)."""
    if pitch is None:
        return "invalid"
    abs_p = abs(pitch)
    if abs_p >= PITCH_THRESHOLD_DEG:
        return "turtle_neck"
    if abs_p >= PITCH_WARN_DEG:
        return "warning"
    return "normal"


def base_status(
    calibrator: BaselineCalibrator,
    pitch: float | None,
    cva_mp_mean: float | None,
    cva_mp_abs_status: str,
) -> tuple[str, str]:
    """MAIN 판정의 base 단계 (override 전). Returns (status, mode).

    - calibrated면 delta 기반 worst-wins → mode="delta" (메인 경로)
    - 미 calibrated면 pitch_abs vs cva_mp abs 상태 worst-wins → mode="abs"

    Parameters
    ----------
    cva_mp_abs_status : str
        `compute_cva_mp(...)["status"]` — RGB만으로 계산된 CVA의 절대
        임계 상태. abs 모드에서 pitch와 worst-wins 비교용.
    """
    if calibrator.calibrated:
        d_pitch = calibrator.delta_pitch(pitch)
        d_cva = calibrator.delta_cva(cva_mp_mean)
        return status_from_delta(d_pitch, d_cva), "delta"
    p_status = pitch_abs_status(pitch)
    worse = (
        p_status if PRIORITY[p_status] >= PRIORITY[cva_mp_abs_status]
        else cva_mp_abs_status
    )
    return worse, "abs"


def resolve_main_status(
    base_status_value: str,
    base_mode: str,
    lean_deg: float | None,
    yaw_gated: bool,
    distance_invalid: bool,
) -> tuple[str, str]:
    """base 상태에 override 3단을 적용한 최종 MAIN. Returns (status, mode).

    draw_overlay / CSV writer / snapshot 세 호출지가 공유 — 향후 오버라이드
    규칙 수정은 이 함수만 손대면 된다.
    """
    if distance_invalid:
        return "distance_invalid", "dist"
    if yaw_gated:
        return "yaw_invalid", "yaw"
    if (
        lean_deg is not None
        and lean_deg >= LEAN_THRESHOLD_DEG
        and base_status_value != "turtle_neck"
    ):
        return "posture_lean", "lean"
    return base_status_value, base_mode
